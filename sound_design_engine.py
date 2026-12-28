"""Next-Level Cinema Sound Design & Pro Mixing Engine for Sadeq Studio.

Provides:
1. `STUDIO_SFX_CATALOG`: 18 art-directed ElevenLabs `eleven_text_to_sound_v3`
   studio Foley & cinema sound cues across 6 professional categories.
2. `ensure_studio_sfx_pack`: one-time cached library builder writing 48 kHz
   stereo 24-bit WAVs (`pcm_s24le`) and exact acoustic attack peak offsets
   (`peak_offset_sec`) into `<SADEQ_DATA_DIR>/sfx-library/studio-v3/manifest.json`
   (strictly outside the repository workspace).
3. `measure_acoustic_peak` & `measure_loudness`: exact transient attack-peak,
   onset, spectral centroid/flatness, and EBU R128 loudness inspection.
4. `render_cinema_mix`: multi-layer pro mixing engine featuring:
   - Exact acoustic peak-transient alignment (`t_target - peak_offset_sec`, ±3 ms)
   - Organic micro-variation (pitch resampling ±1.5%..+4% & velocity humanization)
   - Multi-layer hit stacking (Foley + warm sub body + air/shimmer tail)
   - Static, sweeping, and orbital stereo panning automation
   - Automatic sidechain music ducking (-2.5 dB smooth lookahead/release)
   - Elliptical Mid/Side sub-bass mono-centering (< 110 Hz)
   - Warm oversampled analog tape soft-saturation (zero harsh digital buzz)
   - Two-pass linear FFmpeg `loudnorm` mastering to -14.0 LUFS / -1.5 dBTP

Pure Python stdlib + local FFmpeg (zero external pip dependencies).
"""
from __future__ import annotations

import array
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any, Callable, Sequence
import uuid
import wave

import elevenlabs_bridge as el

ROOT = Path(__file__).resolve().parent
STUDIO_SFX_LIBRARY_VERSION = "studio-v3"
STUDIO_EDITORIAL_LIBRARY_VERSION = "studio-v4-editorial"
WYZOWL_SFX_SUBDIR = "wyzowl-sfx-kit"
STUDIO_SAMPLE_RATE = 48000
STUDIO_CHANNELS = 2
STUDIO_BIT_DEPTH = 24
STUDIO_PEAK_HEADROOM_DBFS = -3.0

# Bilingual Arabic/Iraqi -> English sound-design query aliases so Arabic creative
# briefs find the exact right Foley/SFX across wyzowl-sfx-kit, studio-v3, and studio-v4-editorial.
ARABIC_SFX_ALIASES: dict[str, tuple[str, ...]] = {
    "انتقال": ("whoosh", "transition", "swish", "sweep", "cloth", "paper"),
    "سريع": ("fast", "quick", "zip", "whip", "snappy"),
    "ناعم": ("soft", "gentle", "subtle", "velvet", "silk", "muted"),
    "هادئ": ("soft", "quiet", "gentle", "subtle", "muted", "warm"),
    "خفيف": ("light", "soft", "subtle", "delicate", "micro"),
    "همس": ("whisper", "breath", "air", "quiet", "intimate", "soft"),
    "قوي": ("hard", "heavy", "cinematic", "hit", "impact", "boom"),
    "ضربة": ("impact", "hit", "boom", "thump", "mallet", "slam"),
    "باس": ("boom", "bass", "sub", "drop", "808", "rumble"),
    "سقوط": ("drop", "fall", "boom", "sub"),
    "كليك": ("click", "tap", "interface", "ui", "button", "aperture"),
    "نقرة": ("click", "tap", "interface", "ui", "toggle", "tick"),
    "تكتكة": ("tick", "typewriter", "click", "tap", "wood", "ceramic"),
    "زر": ("button", "click", "interface", "toggle", "switch"),
    "كيبورد": ("keyboard", "typing", "keypress", "keycap", "type", "typewriter"),
    "تايبرايتر": ("typewriter", "typing", "key", "carriage", "keyboard"),
    "كاتبة": ("typewriter", "typing", "key", "carriage"),
    "كتابة": ("typewriter", "typing", "pen", "pencil", "writing", "keyboard", "ink"),
    "طباعة": ("typewriter", "typing", "keyboard", "keypress"),
    "قلم": ("pen", "fountain", "pencil", "ink", "writing", "stroke", "hairline"),
    "حبر": ("pen", "fountain", "ink", "writing", "stroke"),
    "رصاص": ("pencil", "sketch", "hairline", "draw", "writing"),
    "سطر": ("hairline", "line", "pen", "pencil", "carriage", "paper"),
    "صح": ("success", "checkmark", "chime", "notification", "confirm", "ding"),
    "تأكيد": ("confirm", "success", "chime", "notification", "drop", "settle"),
    "إشعار": ("notification", "alert", "message", "ping", "ding"),
    "اشعار": ("notification", "alert", "message", "ping", "ding"),
    "تنبيه": ("alert", "notification", "attention"),
    "كارت": ("card", "pop", "paper", "vellum", "linen", "swipe", "reveal", "landing"),
    "بطاقة": ("card", "pop", "paper", "vellum", "linen", "swipe", "reveal"),
    "سحب": ("swipe", "drag", "hover", "slide", "linen", "paper"),
    "إفلات": ("drop", "confirm", "pop", "landing", "settle"),
    "افلات": ("drop", "confirm", "pop", "landing", "settle"),
    "ظهور": ("appear", "pop", "reveal", "shimmer", "focus"),
    "اختفاء": ("vanish", "dissolve", "zip-out", "reverse"),
    "فلاش": ("flash", "shutter", "aperture", "impact", "shimmer"),
    "كاميرا": ("shutter", "aperture", "camera", "mechanical", "click"),
    "تصاعد": ("riser", "build", "swell", "tension", "cello", "breath"),
    "بناء": ("riser", "build", "swell", "grow"),
    "شعار": ("logo", "sting", "reveal", "boom", "shimmer", "piano"),
    "لوگو": ("logo", "sting", "reveal", "boom", "shimmer", "piano"),
    "خاتمة": ("logo", "sting", "resolve", "piano", "cello", "outro"),
    "نهاية": ("logo", "sting", "resolve", "piano", "cello", "outro"),
    "قلتش": ("glitch", "digital", "static", "scan"),
    "غليتش": ("glitch", "digital", "static", "scan"),
    "تقطيع": ("glitch", "cut", "swish", "whip"),
    "أرقام": ("data", "count", "counter", "chart", "tick", "progress"),
    "ارقام": ("data", "count", "counter", "chart", "tick", "progress"),
    "عداد": ("data", "count", "tick", "clock", "progress"),
    "ورق": ("paper", "linen", "vellum", "foley", "page", "card", "book"),
    "صفحة": ("page", "book", "paper", "turn", "notebook"),
    "كتاب": ("book", "page", "notebook", "paper", "turn"),
    "باب": ("door", "oak", "latch", "wood", "close"),
    "خشب": ("wood", "oak", "door", "walnut", "block"),
    "جمر": ("embers", "hearth", "fire", "crackle", "warm"),
    "نار": ("embers", "hearth", "fire", "crackle"),
    "قماش": ("cloth", "silk", "linen", "fabric", "air"),
    "نفس": ("breath", "air", "hall", "swell", "whisper"),
    "خطوة": ("footstep", "step", "stone", "courtyard", "walk"),
    "بيانو": ("piano", "felt", "note", "warm", "editorial"),
    "تشيلو": ("cello", "bow", "swell", "warm", "strings"),
    "عود": ("oud", "harmonic", "pluck", "arabic", "strings"),
    "كواليس": ("aperture", "tape", "click", "camera", "analog", "editorial"),
    "فولي": ("foley", "organic", "paper", "wood", "cloth", "door", "page"),
    "زجاج": ("glass", "crystal", "shimmer", "chime", "pop"),
    "مدار": ("orbital", "plasma", "hum", "spin", "whoosh"),
    "دوران": ("spin", "orbital", "whoosh", "zoom"),
    "زوم": ("zoom", "whoosh", "swish", "whip"),
    "فلوس": ("money", "coin", "cash", "card"),
    "احتفال": ("celebration", "confetti", "applause", "chime"),
    "ساعة": ("clock", "time", "tick", "timer", "countdown"),
}

_WYZOWL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

STUDIO_SFX_CATEGORIES: dict[str, str] = {
    "ui_micro_foley": "UI Micro-Foley",
    "silk_air_whooshes": "Silk & Air Whooshes",
    "warm_cinematic_sub_impacts": "Warm Cinematic Sub-Impacts & Drops",
    "tactile_keystrokes": "Tactile Keystrokes",
    "orbital_atmospheric": "Orbital / Atmospheric Texture",
    "transition_accents": "Transition Accents",
}

STUDIO_SFX_CATALOG: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------------
    # 1. UI Micro-Foley (5 cues)
    # ------------------------------------------------------------------
    "ui_click_soft": {
        "cue_id": "ui_click_soft",
        "category": "ui_micro_foley",
        "prompt": (
            "Ultra-clean minimal Apple keynote UI micro-click, soft damped ceramic and "
            "matte polymer tactile switch tap, warm woody acoustic body, close-mic studio "
            "foley, crisp gentle transient, zero harsh digital beep, dry natural decay"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.5,
        "description": "Soft damped ceramic/wood UI micro-click",
    },
    "ui_hover_silk": {
        "cue_id": "ui_hover_silk",
        "category": "ui_micro_foley",
        "prompt": (
            "Subtle airy silk UI hover brush, ultra-soft frosted glass glide with delicate "
            "whisper of warm filtered air, modern minimalist software interface micro-foley, "
            "velvety understated texture, clean dry studio recording, no harsh hiss"
        ),
        "duration_seconds": 0.6,
        "prompt_influence": 0.60,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "description": "Silky understated hover/drag air brush",
    },
    "ui_pop_glass": {
        "cue_id": "ui_pop_glass",
        "category": "ui_micro_foley",
        "prompt": (
            "Warm organic frosted glass bubble pop for luxury product UI reveal, soft "
            "resonant rounded wooden thock with delicate airy bloom, refined Apple launch "
            "film micro-foley, no cheap cartoon pop, no metallic sine ring, clean studio"
        ),
        "duration_seconds": 0.6,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.0,
        "description": "Warm frosted glass bubble pop for card/badge reveals",
    },
    "ui_checkmark_chime": {
        "cue_id": "ui_checkmark_chime",
        "category": "ui_micro_foley",
        "prompt": (
            "Delicate warm crystalline glass confirmation chime, soft felt-mallet marimba "
            "and frosted crystal harmonic ping with gentle airy shimmer, refined minimalist "
            "Apple UI success sound, warm understated natural decay, zero harsh bell"
        ),
        "duration_seconds": 0.9,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.0,
        "description": "Refined warm glass/marimba checkmark confirmation chime",
    },
    "ui_drop_confirm": {
        "cue_id": "ui_drop_confirm",
        "category": "ui_micro_foley",
        "prompt": (
            "Tactile magnetic UI file drop confirmation, soft cushioned velvet thud "
            "settling cleanly into place followed by a warm subtle rounded wooden snap, "
            "modern minimalist desktop interface foley, clean dry studio mix"
        ),
        "duration_seconds": 0.8,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.2,
        "description": "Cushioned magnetic file/card drop confirmation",
    },
    # ------------------------------------------------------------------
    # 2. Silk & Air Whooshes (3 cues)
    # ------------------------------------------------------------------
    "whoosh_silk_fast": {
        "cue_id": "whoosh_silk_fast",
        "category": "silk_air_whooshes",
        "prompt": (
            "Fast silky cinematic air whoosh transition, smooth brushed silk cloth and "
            "soft wind pass-by with warm low-mid body, refined Apple keynote motion "
            "transition foley, zero harsh white noise hiss, clean natural wide stereo"
        ),
        "duration_seconds": 0.7,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.5,
        "description": "Fast silky air pass-by whoosh for crisp cuts & fly-ins",
    },
    "whoosh_velvet_wide": {
        "cue_id": "whoosh_velvet_wide",
        "category": "silk_air_whooshes",
        "prompt": (
            "Lush wide stereo velvet cinematic whoosh, deep warm sweeping air current "
            "gliding effortlessly across the soundstage with soft cloth flutter and gentle "
            "sub-air warmth, high-end film motion graphics sweep, no piercing high hiss"
        ),
        "duration_seconds": 1.2,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.8,
        "description": "Wide lush velvet stereo sweep for camera zooms & scene glides",
    },
    "whoosh_morph_sweep": {
        "cue_id": "whoosh_morph_sweep",
        "category": "silk_air_whooshes",
        "prompt": (
            "Organic fluid morphing sweep whoosh, smooth resonant airy filter glide "
            "blended with silky rushing breath and delicate glass harmonic sheen, luxury "
            "tech product scene transformation sound design, clean cinema mix"
        ),
        "duration_seconds": 1.1,
        "prompt_influence": 0.60,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.5,
        "description": "Fluid morph sweep with soft glass harmonic air sheen",
    },
    # ------------------------------------------------------------------
    # 3. Warm Cinematic Sub-Impacts & Drops (4 cues)
    # ------------------------------------------------------------------
    "sub_impact_warm": {
        "cue_id": "sub_impact_warm",
        "category": "warm_cinematic_sub_impacts",
        "prompt": (
            "Warm deep cinematic sub-bass impact hit, soft felt mallet striking muted "
            "concert bass drum layered with smooth 50Hz analog sub drop and subtle dark "
            "room air tail, refined Apple launch film punctuation, zero distortion"
        ),
        "duration_seconds": 1.4,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -3.0,
        "description": "Warm felt-mallet cinematic sub impact with clean decay",
    },
    "sub_portal_flip": {
        "cue_id": "sub_portal_flip",
        "category": "warm_cinematic_sub_impacts",
        "prompt": (
            "Cinematic 3D portal flip transition, smooth reverse air suction pulling "
            "cleanly into a warm deep muted sub-bass bloom with velvety wide stereo "
            "release, sleek futuristic luxury film edit transition, clean studio mix"
        ),
        "duration_seconds": 1.5,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -3.0,
        "description": "Reverse-air suction into warm deep portal flip bloom",
    },
    "supernova_expand": {
        "cue_id": "supernova_expand",
        "category": "warm_cinematic_sub_impacts",
        "prompt": (
            "Lush cinematic supernova light expansion, deep warm sub-bass swell blooming "
            "effortlessly into wide shimmering airy atmospheric harmonics and soft glowing "
            "frosted glass resonance, majestic luxury tech reveal, no harsh explosion"
        ),
        "duration_seconds": 2.2,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -3.2,
        "description": "Majestic warm sub-to-shimmer supernova expansion",
    },
    "cinematic_resolve_boom": {
        "cue_id": "cinematic_resolve_boom",
        "category": "warm_cinematic_sub_impacts",
        "prompt": (
            "Refined deep cinematic final logo resolve boom, warm resonant low-end sub "
            "drop with velvety dark hall decay and subtle ethereal harmonic glow fading "
            "smoothly to pure silence, premium brand film outro punctuation"
        ),
        "duration_seconds": 2.4,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -3.0,
        "description": "Deep velvety brand outro resolve boom with ethereal tail",
    },
    # ------------------------------------------------------------------
    # 4. Tactile Keystrokes (2 cues)
    # ------------------------------------------------------------------
    "typing_mechanical_burst": {
        "cue_id": "typing_mechanical_burst",
        "category": "tactile_keystrokes",
        "prompt": (
            "Close-mic creamy lubricated custom mechanical keyboard typing burst, "
            "rhythmic soft thocky PBT keycaps typing a short phrase smoothly and "
            "naturally, cozy high-end studio desk foley, warm damped acoustics, no clack"
        ),
        "duration_seconds": 1.8,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.8,
        "description": "Natural rhythmic creamy custom mechanical typing burst",
    },
    "key_tap_creamy": {
        "cue_id": "key_tap_creamy",
        "category": "tactile_keystrokes",
        "prompt": (
            "Single crisp creamy thocky custom mechanical keyboard keycap press, "
            "lubricated tactile switch close-mic studio foley, warm deep damped desk "
            "resonance, ultra-clean single natural keystroke, zero metallic ping"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "description": "Single creamy thocky mechanical keycap tap for custom cadence",
    },
    # ------------------------------------------------------------------
    # 5. Orbital / Atmospheric Texture (3 cues)
    # ------------------------------------------------------------------
    "orbital_plasma_hum": {
        "cue_id": "orbital_plasma_hum",
        "category": "orbital_atmospheric",
        "prompt": (
            "Seamless looping warm ethereal orbital plasma energy hum, gentle swirling "
            "analog synth air currents with subtle sparkling crystalline harmonics and "
            "deep velvety low-mid pulse, calm futuristic cinema atmosphere, zero harsh buzz"
        ),
        "duration_seconds": 4.0,
        "prompt_influence": 0.60,
        "loop": True,
        "align_default": "start",
        "default_duck_db": 0.0,
        "description": "Seamless looping ethereal orbital plasma texture",
    },
    "riser_airy_crystalline": {
        "cue_id": "riser_airy_crystalline",
        "category": "orbital_atmospheric",
        "prompt": (
            "Smooth cinematic airy crystalline riser swell, delicate breathy wind sweep "
            "ascending with shimmering frosted glass harmonics and subtle warm sub tension "
            "building cleanly to a crisp peak, refined premium tech film transition"
        ),
        "duration_seconds": 1.8,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -2.0,
        "description": "Airy crystalline harmonic tension riser peaking at the cut",
    },
    "shimmer_emerald_reveal": {
        "cue_id": "shimmer_emerald_reveal",
        "category": "orbital_atmospheric",
        "prompt": (
            "Ethereal luxury glass light-refraction shimmer reveal, delicate airy harmonic "
            "sparkle blooming softly with warm velvety acoustic glow, refined high-craft "
            "visual reveal atmosphere, zero piercing high frequencies, clean studio tail"
        ),
        "duration_seconds": 1.6,
        "prompt_influence": 0.60,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.8,
        "description": "Delicate glass light-refraction shimmer tail for reveals",
    },
    # ------------------------------------------------------------------
    # 6. Transition Accents (1 cue)
    # ------------------------------------------------------------------
    "tick_precision_soft": {
        "cue_id": "tick_precision_soft",
        "category": "transition_accents",
        "prompt": (
            "Refined Swiss mechanical watch precision micro-tick, ultra-clean damped "
            "wooden and brushed steel single tactile click, close-mic luxury foley accent, "
            "warm tight crisp transient, zero harsh metallic ringing"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "description": "Swiss mechanical watch precision damped micro-tick",
    },
}

# ---------------------------------------------------------------------------
# Studio v4 Editorial & Organic Cinema Foley Library (24 cues, 6 categories)
# Built specifically for interviews, Arabic editorial typography, documentaries,
# and subtle voice-first sound design (ZERO repetitive harsh whooshes!).
# ---------------------------------------------------------------------------

EDITORIAL_SFX_CATEGORIES: dict[str, str] = {
    "writing_typewriter": "Writing, Typewriter & Pen Foley",
    "paper_editorial": "Paper, Book & Editorial Card Foley",
    "organic_scene_foley": "Organic Scene & Atmospheric Foley",
    "musical_organic_accents": "Intimate Musical & Acoustic Accents",
    "tactile_editorial_ticks": "Tactile Editorial & Camera Micro-Ticks",
}

EDITORIAL_SFX_CATALOG: dict[str, dict[str, Any]] = {
    # 1. Writing, Typewriter & Pen Foley (6 cues)
    "ed_typewriter_key_a": {
        "cue_id": "ed_typewriter_key_a",
        "category": "writing_typewriter",
        "prompt": (
            "Single gentle press of one antique vintage mechanical typewriter key, "
            "warm muted damped hammer striking cotton paper, intimate close-mic studio "
            "foley, soft woody desk resonance, quiet natural decay, zero shrill metallic clack"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.72,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -18.0,
        "use_for": ["typewriter text animation", "character-by-character typing", "editorial caption reveal"],
        "avoid_for": ["whoosh", "hard impact", "zoom transition"],
        "tags": ["typewriter", "typing", "key", "vintage", "writing", "text", "soft"],
        "description": "Warm muted vintage typewriter single keystroke (variant A)",
    },
    "ed_typewriter_key_b": {
        "cue_id": "ed_typewriter_key_b",
        "category": "writing_typewriter",
        "prompt": (
            "Single soft slightly deeper mechanical typewriter keystroke on thick paper, "
            "vintage Olympia typewriter warm damped mechanical tap, close-mic documentary "
            "foley, intimate quiet click with soft wooden body, zero harsh ring"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.72,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -18.0,
        "use_for": ["typewriter text animation", "typing rhythm variation", "round-robin keystroke"],
        "avoid_for": ["whoosh", "hard impact", "zoom transition"],
        "tags": ["typewriter", "typing", "key", "vintage", "writing", "text", "soft"],
        "description": "Slightly deeper muted vintage typewriter keystroke (variant B)",
    },
    "ed_typewriter_key_c": {
        "cue_id": "ed_typewriter_key_c",
        "category": "writing_typewriter",
        "prompt": (
            "Single delicate light vintage typewriter key tap, subtle airy mechanical "
            "keycap press on textured cream paper, understated cozy studio foley, "
            "very short clean gentle transient, zero loud clatter"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.72,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -19.0,
        "use_for": ["typewriter text animation", "light typing cadence", "soft footnote typing"],
        "avoid_for": ["whoosh", "hard impact", "zoom transition"],
        "tags": ["typewriter", "typing", "key", "light", "writing", "text", "soft"],
        "description": "Delicate lighter vintage typewriter keystroke (variant C)",
    },
    "ed_typewriter_carriage_soft": {
        "cue_id": "ed_typewriter_carriage_soft",
        "category": "writing_typewriter",
        "prompt": (
            "Soft quiet vintage mechanical typewriter carriage gently gliding back into "
            "place with a subtle muted wooden detent stop, no loud bell, intimate documentary "
            "desk foley, warm understated line return"
        ),
        "duration_seconds": 0.7,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "under_voiceover_db": -17.0,
        "use_for": ["typewriter line finish", "hero word settle after typing", "editorial line return"],
        "avoid_for": ["hard impact", "fast whip whoosh"],
        "tags": ["typewriter", "carriage", "return", "line", "writing", "soft"],
        "description": "Soft vintage typewriter carriage glide & muted detent (no loud bell)",
    },
    "ed_fountain_pen_stroke": {
        "cue_id": "ed_fountain_pen_stroke",
        "category": "writing_typewriter",
        "prompt": (
            "Close-mic gold nib fountain pen gliding smoothly in one graceful stroke across "
            "textured archival cotton paper, warm intimate subtle ink friction whisper, "
            "refined calm documentary foley, zero harsh scratching"
        ),
        "duration_seconds": 0.9,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.0,
        "under_voiceover_db": -16.0,
        "use_for": ["pen write text reveal", "hairline underline draw", "calligraphy or split-reveal line"],
        "avoid_for": ["whoosh", "bass drop", "digital glitch"],
        "tags": ["pen", "fountain", "ink", "writing", "stroke", "hairline", "paper", "soft"],
        "description": "Intimate gold-nib fountain pen stroke on textured cotton paper",
    },
    "ed_pencil_hairline_draw": {
        "cue_id": "ed_pencil_hairline_draw",
        "category": "writing_typewriter",
        "prompt": (
            "Close-mic soft 2B graphite pencil drawing one clean steady straight hairline "
            "across thick matte sketching paper, gentle organic dry grain, calm understated "
            "editorial studio foley, clean natural fade"
        ),
        "duration_seconds": 0.7,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["editorial divider line draw", "split curtain frame", "underline stroke"],
        "avoid_for": ["whoosh", "bass drop", "digital glitch"],
        "tags": ["pencil", "graphite", "draw", "hairline", "line", "sketch", "writing", "soft"],
        "description": "Clean soft graphite pencil drawing a straight editorial hairline",
    },
    # 2. Paper, Book & Editorial Card Foley (4 cues)
    "ed_linen_paper_slide": {
        "cue_id": "ed_linen_paper_slide",
        "category": "paper_editorial",
        "prompt": (
            "Subtle heavy matte linen card gliding gently across a dark wool felt desk, "
            "soft warm dry organic whisper of fine paper movement, refined quiet alternative "
            "to synthetic whoosh for masked text reveals, zero high-frequency hiss"
        ),
        "duration_seconds": 0.6,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["masked text line rise", "editorial caption slide", "soft non-whoosh transition"],
        "avoid_for": ["heavy impact", "fast zoom"],
        "tags": ["paper", "linen", "slide", "mask", "rise", "reveal", "editorial", "soft"],
        "description": "Heavy matte linen paper sliding softly on wool felt (mask-rise reveal)",
    },
    "ed_book_page_turn_warm": {
        "cue_id": "ed_book_page_turn_warm",
        "category": "paper_editorial",
        "prompt": (
            "Authentic quiet archival hardcover book page lifted gently and turned softly "
            "in a silent library room, warm thick parchment flutter and calm settle, "
            "intimate natural studio documentary foley, zero harsh crinkle"
        ),
        "duration_seconds": 0.8,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "under_voiceover_db": -16.0,
        "use_for": ["book or scripture B-roll", "chapter transition", "editorial quote plate"],
        "avoid_for": ["fast glitch", "heavy bass hit"],
        "tags": ["book", "page", "turn", "parchment", "paper", "quran", "chapter", "soft"],
        "description": "Quiet archival hardcover book page turn in a still room",
    },
    "ed_vellum_card_settle": {
        "cue_id": "ed_vellum_card_settle",
        "category": "paper_editorial",
        "prompt": (
            "Single crisp understated thick cream vellum cardstock gently placed down "
            "onto a matte dark wooden table, subtle warm papery settle with soft muted tap, "
            "minimalist editorial documentary foley"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["quote card lock-in", "editorial stat settle", "subtle text anchor"],
        "avoid_for": ["riser", "long whoosh"],
        "tags": ["card", "vellum", "paper", "settle", "editorial", "anchor", "soft"],
        "description": "Thick cream cardstock settling softly onto dark wood",
    },
    "ed_notebook_close_soft": {
        "cue_id": "ed_notebook_close_soft",
        "category": "paper_editorial",
        "prompt": (
            "Leather-bound notebook closing softly and gently on a quiet desk, muted warm "
            "puff of air and soft cushioned cover thud, intimate calm editorial foley"
        ),
        "duration_seconds": 0.6,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.2,
        "under_voiceover_db": -16.0,
        "use_for": ["conclusive thought", "act closure", "warm tactile cut"],
        "avoid_for": ["typewriter", "bright chime"],
        "tags": ["notebook", "book", "close", "leather", "paper", "thud", "soft"],
        "description": "Soft leather journal gently closing on a quiet desk",
    },
    # 3. Organic Scene & Atmospheric Foley (5 cues)
    "ed_oak_door_latch_soft": {
        "cue_id": "ed_oak_door_latch_soft",
        "category": "organic_scene_foley",
        "prompt": (
            "Heavy ancient oak sanctuary wooden door quietly closing and settling home "
            "with a soft muted aged brass latch click in a hushed stone hallway, distant "
            "intimate cinematic foley, warm low resonance, zero loud slam"
        ),
        "duration_seconds": 1.1,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.5,
        "under_voiceover_db": -17.0,
        "use_for": ["door visual metaphor", "boundary closure", "architectural B-roll"],
        "avoid_for": ["typewriter", "bright UI pop"],
        "tags": ["door", "oak", "wood", "latch", "close", "foley", "organic", "soft"],
        "description": "Heavy ancient oak door gently latching shut in a quiet hall",
    },
    "ed_hearth_embers_bed": {
        "cue_id": "ed_hearth_embers_bed",
        "category": "organic_scene_foley",
        "prompt": (
            "Intimate quiet dying wooden hearth embers softly crackling in a hushed dark "
            "room, delicate tiny warm coal pops and faint cozy ash glow, ultra-restrained "
            "documentary texture, zero loud roaring flames"
        ),
        "duration_seconds": 3.0,
        "prompt_influence": 0.65,
        "loop": True,
        "align_default": "start",
        "default_duck_db": 0.0,
        "under_voiceover_db": -18.0,
        "use_for": ["embers visual metaphor", "intimate emotional reflection", "quiet warmth bed"],
        "avoid_for": ["fast commercial cut", "tech UI"],
        "tags": ["embers", "hearth", "fire", "crackle", "warm", "intimate", "bed", "soft"],
        "description": "Quiet intimate dying wood-hearth ember crackle texture",
    },
    "ed_cloth_silk_air": {
        "cue_id": "ed_cloth_silk_air",
        "category": "organic_scene_foley",
        "prompt": (
            "Real foley recording of a linen curtain gently brushing against a wooden window "
            "frame in a quiet room, soft natural fabric rustle and gentle cotton cloth slide, "
            "close-mic film set foley"
        ),
        "duration_seconds": 0.6,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.0,
        "under_voiceover_db": -19.0,
        "use_for": ["gentle cut transition", "mask rise reveal", "subtle visual pivot"],
        "avoid_for": ["typewriter", "hard impact"],
        "tags": ["cloth", "silk", "fabric", "air", "breath", "subtle", "transition", "soft"],
        "description": "Natural linen fabric brush foley (organic non-synthetic transition)",
    },
    "ed_courtyard_step_distant": {
        "cue_id": "ed_courtyard_step_distant",
        "category": "organic_scene_foley",
        "prompt": (
            "Single quiet distant leather-sole footstep on ancient cool stone courtyard "
            "paving in calm dusk stillness, subtle warm stone air reflection, restrained "
            "art-film foley, zero harsh heel clack"
        ),
        "duration_seconds": 0.7,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.0,
        "under_voiceover_db": -18.0,
        "use_for": ["stone path B-roll", "solitary journey metaphor", "grounded pacing accent"],
        "avoid_for": ["typewriter", "bright UI"],
        "tags": ["footstep", "step", "stone", "path", "courtyard", "foley", "organic", "soft"],
        "description": "Single quiet distant footstep on an ancient stone path",
    },
    "ed_hall_air_breath_swell": {
        "cue_id": "ed_hall_air_breath_swell",
        "category": "organic_scene_foley",
        "prompt": (
            "Field recording of gentle morning breeze drifting softly through an empty "
            "stone mosque courtyard archway, quiet natural acoustic hall air and subtle "
            "distant breeze stillness, calm documentary location sound"
        ),
        "duration_seconds": 1.6,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["sky beam B-roll", "focus-expand text reveal", "spiritual light shift"],
        "avoid_for": ["typewriter", "fast commercial"],
        "tags": ["air", "breath", "hall", "sky", "light", "swell", "focus", "soft"],
        "description": "Calm acoustic courtyard air breeze for light/sky reveals",
    },
    # 4. Intimate Musical & Acoustic Accents (5 cues)
    "ed_felt_piano_note_low": {
        "cue_id": "ed_felt_piano_note_low",
        "category": "musical_organic_accents",
        "prompt": (
            "Single intimate muted upright felt piano low D note played very softly, "
            "delicate felt hammer cushion audible, warm wooden room decay fading peacefully "
            "into silence, Nils Frahm documentary punctuation, zero harsh attack"
        ),
        "duration_seconds": 1.8,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.2,
        "under_voiceover_db": -16.0,
        "use_for": ["emotional turn", "whisper hold beat", "quiet documentary punctuation"],
        "avoid_for": ["fast tech UI", "aggressive cut"],
        "tags": ["piano", "felt", "note", "low", "warm", "intimate", "emotional", "soft"],
        "description": "Single intimate muted upright felt-piano warm low note",
    },
    "ed_felt_piano_note_mid": {
        "cue_id": "ed_felt_piano_note_mid",
        "category": "musical_organic_accents",
        "prompt": (
            "Single delicate muted upright felt piano middle A note played softly with "
            "gentle acoustic warmth and natural wooden room decay, calm contemplative "
            "cinema accent, zero bright chime harshness"
        ),
        "duration_seconds": 1.6,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["word stagger accent", "thoughtful highlight", "warm editorial punctuation"],
        "avoid_for": ["aggressive boom", "glitch"],
        "tags": ["piano", "felt", "note", "mid", "warm", "editorial", "soft"],
        "description": "Single delicate muted upright felt-piano middle note",
    },
    "ed_cello_bow_swell": {
        "cue_id": "ed_cello_bow_swell",
        "category": "musical_organic_accents",
        "prompt": (
            "Warm intimate solo acoustic cello low-mid slow bow breath swell in a dark "
            "wooden studio, soft rosin texture blooming gently and fading smoothly, "
            "deep contemplative documentary emotion, restrained volume"
        ),
        "duration_seconds": 2.0,
        "prompt_influence": 0.65,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.5,
        "under_voiceover_db": -16.0,
        "use_for": ["focus-expand hero reveal", "deep conviction beat", "mihrab light shift"],
        "avoid_for": ["typewriter", "snappy click"],
        "tags": ["cello", "bow", "strings", "swell", "warm", "deep", "focus", "soft"],
        "description": "Warm solo acoustic cello slow bow breath swell",
    },
    "ed_oud_harmonic_whisper": {
        "cue_id": "ed_oud_harmonic_whisper",
        "category": "musical_organic_accents",
        "prompt": (
            "Ultra-delicate single muted acoustic Arabic oud warm low string harmonic "
            "plucked very gently with thumb in a quiet wooden room, subtle poetic decay "
            "into stillness, refined authentic Arabic editorial punctuation"
        ),
        "duration_seconds": 1.6,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "onset",
        "default_duck_db": -1.0,
        "under_voiceover_db": -17.0,
        "use_for": ["Arabic heritage accent", "poetic keyword", "sky/spiritual reveal"],
        "avoid_for": ["tech glitch", "heavy boom"],
        "tags": ["oud", "arabic", "pluck", "harmonic", "strings", "warm", "poetic", "soft"],
        "description": "Ultra-delicate single muted Arabic oud harmonic whisper",
    },
    "ed_felt_mallet_thump": {
        "cue_id": "ed_felt_mallet_thump",
        "category": "musical_organic_accents",
        "prompt": (
            "Real acoustic recording of a soft wool timpani mallet gently tapping a "
            "hand-held wooden Persian daf frame drum once in a quiet wooden hall, warm "
            "natural skin thump and organic room resonance, restrained quiet volume"
        ),
        "duration_seconds": 1.1,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -1.5,
        "under_voiceover_db": -16.0,
        "use_for": ["editorial anchor word", "decisive conviction word", "warm grounded emphasis"],
        "avoid_for": ["typewriter", "whisper fade"],
        "tags": ["mallet", "felt", "thump", "drum", "anchor", "warm", "organic", "soft"],
        "description": "Soft wool mallet warm acoustic frame-drum thump",
    },
    # 5. Tactile Editorial & Camera Micro-Ticks (4 cues)
    "ed_ceramic_tick_soft": {
        "cue_id": "ed_ceramic_tick_soft",
        "category": "tactile_editorial_ticks",
        "prompt": (
            "Close-mic foley recording of a small ceramic espresso cup gently set down "
            "onto a wooden coaster on a quiet café table, single tiny subtle porcelain tap, "
            "natural organic dry acoustic tick"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -20.0,
        "use_for": ["word stagger entrance", "timeline marker", "subtle bullet reveal"],
        "avoid_for": ["heavy impact", "whoosh"],
        "tags": ["ceramic", "tick", "micro", "word", "stagger", "tactile", "soft"],
        "description": "Tiny organic ceramic-on-wood micro-tick for word staggers",
    },
    "ed_wood_block_muted": {
        "cue_id": "ed_wood_block_muted",
        "category": "tactile_editorial_ticks",
        "prompt": (
            "Single warm quiet damped dark walnut wood micro-tap, close-mic organic "
            "acoustic foley, gentle dry rounded wooden pulse, zero hollow clack"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.70,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -19.0,
        "use_for": ["RTL word rhythm", "subtle editorial beat", "making-of card entry"],
        "avoid_for": ["whoosh", "riser"],
        "tags": ["wood", "walnut", "tap", "tick", "organic", "word", "soft"],
        "description": "Warm quiet damped walnut wood micro-tap",
    },
    "ed_camera_aperture_click": {
        "cue_id": "ed_camera_aperture_click",
        "category": "tactile_editorial_ticks",
        "prompt": (
            "Authentic vintage Leica mechanical lens aperture ring single micro-click, "
            "crisp delicate precision machined brass detent in quiet room, refined "
            "editorial lock-in texture, zero loud camera shutter slap"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.72,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -19.0,
        "use_for": ["editorial lock-in", "making-of panel highlight", "precision cut frame"],
        "avoid_for": ["whoosh", "long swell"],
        "tags": ["camera", "aperture", "leica", "click", "precision", "lock", "soft"],
        "description": "Precision vintage Leica aperture ring micro-click",
    },
    "ed_analog_tape_click": {
        "cue_id": "ed_analog_tape_click",
        "category": "tactile_editorial_ticks",
        "prompt": (
            "Subtle warm vintage Nagra reel-to-reel analog tape transport soft tactile "
            "switch engage, muted warm studio hardware foley, calm documentary authenticity"
        ),
        "duration_seconds": 0.5,
        "prompt_influence": 0.68,
        "loop": False,
        "align_default": "peak",
        "default_duck_db": -0.8,
        "under_voiceover_db": -18.0,
        "use_for": ["interview opening", "making-of monitor power-on", "archival cut"],
        "avoid_for": ["bright pop", "digital glitch"],
        "tags": ["tape", "analog", "nagra", "click", "switch", "interview", "soft"],
        "description": "Warm vintage analog tape transport soft switch click",
    },
}

# Strict semantic pairing between text animation archetypes and their allowed subtle SFX.
# Prevents amateur mismatches such as putting a whoosh onto a typewriter animation!
TEXT_ANIMATION_SFX_RULES: dict[str, dict[str, Any]] = {
    "typewriter": {
        "preferred_cues": [
            "ed_typewriter_key_a",
            "ed_typewriter_key_b",
            "ed_typewriter_key_c",
            "ed_typewriter_carriage_soft",
            "wyzowl:keyboard-letter-soft",
            "wyzowl:keyboard-typing-steady-short",
        ],
        "avoid_terms": ["whoosh", "swish", "boom", "impact", "riser", "shimmer"],
        "recommended_gain_db_under_vo": -19.5,
        "max_gain_db_under_vo": -15.0,
        "allow_burst_pool": True,
        "guidance_ar": "للكتابة بالتايبرايتر: تكتكات ناعمة متناوبة (A/B/C) متزامنة مع الحروف وبمستوى هادئ جداً، وممنوع نهائياً استخدام Whoosh أو Impact.",
    },
    "pen_write": {
        "preferred_cues": [
            "ed_fountain_pen_stroke",
            "ed_pencil_hairline_draw",
            "wyzowl:writing-pen-write",
            "wyzowl:writing-pencil-draw",
        ],
        "avoid_terms": ["whoosh", "boom", "impact", "glitch", "keyboard"],
        "recommended_gain_db_under_vo": -18.0,
        "max_gain_db_under_vo": -14.0,
        "allow_burst_pool": False,
        "guidance_ar": "للخط والكتابة بالقلم أو رسم السطر: صوت قلم حبر أو رصاص خفيف على ورق، مو whoosh.",
    },
    "split_reveal": {
        "preferred_cues": [
            "ed_pencil_hairline_draw",
            "ed_fountain_pen_stroke",
            "ed_linen_paper_slide",
            "ed_camera_aperture_click",
        ],
        "avoid_terms": ["boom", "hard", "glitch", "whoosh"],
        "recommended_gain_db_under_vo": -18.5,
        "max_gain_db_under_vo": -14.0,
        "allow_burst_pool": False,
        "guidance_ar": "للانقسام بالخط الشعري (Split Reveal): سحبة قلم رصاص ناعمة أو حركة ورق كتان خفيفة.",
    },
    "mask_rise": {
        "preferred_cues": [
            "ed_linen_paper_slide",
            "ed_cloth_silk_air",
            "wyzowl:foley-paper-slide",
            "wyzowl:foley-fabric-slide",
        ],
        "avoid_terms": ["boom", "impact", "hard", "keyboard", "glitch"],
        "recommended_gain_db_under_vo": -19.0,
        "max_gain_db_under_vo": -14.5,
        "allow_burst_pool": False,
        "guidance_ar": "لصعود النص من قناع أفقي (Mask Rise): حفيف ورق كتان أو قماش خفيف جداً بدل whoosh قوي.",
    },
    "word_stagger": {
        "preferred_cues": [
            "ed_ceramic_tick_soft",
            "ed_wood_block_muted",
            "ed_felt_piano_note_mid",
            "ed_linen_paper_slide",
        ],
        "avoid_terms": ["whoosh", "boom", "hard", "impact", "riser"],
        "recommended_gain_db_under_vo": -20.0,
        "max_gain_db_under_vo": -15.0,
        "allow_burst_pool": True,
        "guidance_ar": "لظهور الكلمات بالتتابع (Word Stagger): تكتكة سيراميك/خشب خفيفة جداً أو نوتة بيانو مكتومة.",
    },
    "focus_expand": {
        "preferred_cues": [
            "ed_cello_bow_swell",
            "ed_hall_air_breath_swell",
            "ed_oud_harmonic_whisper",
        ],
        "avoid_terms": ["click", "keyboard", "typewriter", "hard", "glitch"],
        "recommended_gain_db_under_vo": -17.5,
        "max_gain_db_under_vo": -13.5,
        "allow_burst_pool": False,
        "guidance_ar": "للتركيز البصري التدريجي (Focus Expand): تنفّس قوس تشيلو أو هواء قاعة دافئ أو همسة عود.",
    },
    "editorial_anchor": {
        "preferred_cues": [
            "ed_felt_mallet_thump",
            "ed_vellum_card_settle",
            "ed_camera_aperture_click",
            "ed_notebook_close_soft",
        ],
        "avoid_terms": ["keyboard", "typewriter", "whoosh", "glitch"],
        "recommended_gain_db_under_vo": -17.0,
        "max_gain_db_under_vo": -13.0,
        "allow_burst_pool": False,
        "guidance_ar": "لكلمة محورية حازمة (Editorial Anchor): ضربة ماليت لباد مكتومة دافية أو ثبات كرت ورقي بدون تضخيم.",
    },
    "book_plate": {
        "preferred_cues": [
            "ed_book_page_turn_warm",
            "ed_fountain_pen_stroke",
            "ed_vellum_card_settle",
            "wyzowl:props-page-turn",
        ],
        "avoid_terms": ["glitch", "whoosh", "hard", "boom"],
        "recommended_gain_db_under_vo": -17.5,
        "max_gain_db_under_vo": -13.5,
        "allow_burst_pool": False,
        "guidance_ar": "لمشهد كتاب أو اقتباس تحريري: تقليب صفحة حقيقي هادئ أو لمسة قلم حبر.",
    },
    "whisper_hold": {
        "preferred_cues": [
            "ed_felt_piano_note_low",
            "ed_hearth_embers_bed",
            "ed_oud_harmonic_whisper",
        ],
        "avoid_terms": ["whoosh", "impact", "boom", "click", "keyboard", "typewriter"],
        "recommended_gain_db_under_vo": -20.5,
        "max_gain_db_under_vo": -16.0,
        "allow_burst_pool": False,
        "guidance_ar": "للخاتمة الهادئة أو لحظات الصمت المشحون: نوتة بيانو مكتومة واحدة أو جمر خافت — ويفضّل الصمت التام حول الكلمة الأخيرة.",
    },
}

# Mapping from Sadeq Studio's 5 legacy canonical SFX names to studio-v3 cues
CANONICAL_TO_STUDIO_V3: dict[str, tuple[str, ...]] = {
    "whoosh_soft": ("whoosh_silk_fast", "whoosh_velvet_wide"),
    "thump_soft": ("sub_impact_warm", "cinematic_resolve_boom"),
    "pop_subtle": ("ui_pop_glass", "ui_drop_confirm"),
    "tick_muted": ("tick_precision_soft", "ui_click_soft"),
    "riser_soft": ("riser_airy_crystalline", "shimmer_emerald_reveal"),
}

# Ready-made multi-layer cinema stacking recipes for common motion moments
CINEMA_STACK_RECIPES: dict[str, list[dict[str, Any]]] = {
    "hero_impact": [
        {"cue": "sub_impact_warm", "gain_db": -1.0, "offset_ms": 0.0, "pan": 0.0},
        {"cue": "whoosh_silk_fast", "gain_db": -5.5, "offset_ms": -18.0, "pan": (-0.35, 0.35)},
        {"cue": "shimmer_emerald_reveal", "gain_db": -12.0, "offset_ms": 20.0, "pan": 0.0},
    ],
    "glass_reveal": [
        {"cue": "ui_pop_glass", "gain_db": -1.5, "offset_ms": 0.0, "pan": 0.0},
        {"cue": "shimmer_emerald_reveal", "gain_db": -10.5, "offset_ms": 15.0, "pan": (-0.25, 0.25)},
    ],
    "portal_transition": [
        {"cue": "sub_portal_flip", "gain_db": -1.0, "offset_ms": 0.0, "pan": 0.0},
        {"cue": "whoosh_velvet_wide", "gain_db": -4.5, "offset_ms": -10.0, "pan": (-0.65, 0.65)},
    ],
    "checkmark_pop": [
        {"cue": "ui_checkmark_chime", "gain_db": -2.5, "offset_ms": 0.0},
        {"cue": "ui_click_soft", "gain_db": -8.0, "offset_ms": -4.0},
    ],
    "supernova_reveal": [
        {"cue": "supernova_expand", "gain_db": -0.5, "offset_ms": 0.0, "pan": 0.0},
        {"cue": "sub_impact_warm", "gain_db": -6.0, "offset_ms": 0.0, "pan": 0.0},
        {"cue": "whoosh_morph_sweep", "gain_db": -7.5, "offset_ms": -25.0, "pan": (-0.5, 0.5)},
    ],
}

_EBUR_I_RE = re.compile(r"Integrated loudness:\s*I:\s*([+-]?\d+(?:\.\d+)?)\s*LUFS", re.S)
_EBUR_LRA_RE = re.compile(r"Loudness range:\s*LRA:\s*([+-]?\d+(?:\.\d+)?)\s*LU", re.S)
_EBUR_TPK_RE = re.compile(r"True peak:\s*Peak:\s*([+-]?\d+(?:\.\d+)?)\s*dBFS", re.S)
_MAX_VOL_RE = re.compile(r"max_volume:\s*([+-]?\d+(?:\.\d+)?)\s*dB")
_LOUDNORM_JSON_RE = re.compile(r"\{\s*\"input_i\"\s*:.*?\}", re.S)


def _find_bin(name: str, env_override: str | None = None) -> str:
    if env_override and os.environ.get(env_override):
        candidate = os.environ[env_override]
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Required local tool {name!r} was not found on PATH")
    return found


def resolve_data_dir(
    data_dir: os.PathLike | str | None = None,
    *,
    env: dict[str, str] | None = None,
    config_path: os.PathLike | str | None = None,
) -> Path:
    """Resolve Sadeq Studio's configured local data directory (never repo workspace when configured)."""
    if data_dir is not None and str(data_dir).strip():
        return Path(data_dir).expanduser().resolve()
    cur_env = os.environ if env is None else env
    if cur_env.get("SADEQ_DATA_DIR") and cur_env["SADEQ_DATA_DIR"].strip():
        return Path(cur_env["SADEQ_DATA_DIR"].strip()).expanduser().resolve()
    cfg_path = (
        Path(config_path)
        if config_path is not None
        else (Path.home() / ".config" / "sadeq-studio" / "runtime.json")
    )
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("data_dir"), str) and raw["data_dir"].strip():
                return Path(raw["data_dir"].strip()).expanduser().resolve()
        except (OSError, ValueError, TypeError):
            pass
    return (ROOT / "data").resolve()


def studio_sfx_dir(data_dir: os.PathLike | str | None = None) -> Path:
    """Return `<SADEQ_DATA_DIR>/sfx-library/studio-v3`."""
    return resolve_data_dir(data_dir) / "sfx-library" / STUDIO_SFX_LIBRARY_VERSION


def editorial_sfx_dir(data_dir: os.PathLike | str | None = None) -> Path:
    """Return `<SADEQ_DATA_DIR>/sfx-library/studio-v4-editorial` (24 organic editorial Foley WAVs)."""
    return resolve_data_dir(data_dir) / "sfx-library" / STUDIO_EDITORIAL_LIBRARY_VERSION


def wyzowl_sfx_dir(data_dir: os.PathLike | str | None = None) -> Path:
    """Return `<SADEQ_DATA_DIR>/sfx-library/wyzowl-sfx-kit` (320 CC0 48kHz/24-bit WAVs)."""
    return resolve_data_dir(data_dir) / "sfx-library" / WYZOWL_SFX_SUBDIR


def load_wyzowl_catalog(data_dir: os.PathLike | str | None = None) -> dict[str, Any]:
    """Load and index `<SADEQ_DATA_DIR>/sfx-library/wyzowl-sfx-kit/sounds.json` if installed.

    Returns `{installed, library_dir, count, categories, sounds_by_id, guide_path}`.
    Cached in memory by `(sounds_json_path, mtime)` for sub-millisecond lookups.
    """
    kit_dir = wyzowl_sfx_dir(data_dir)
    sounds_json = kit_dir / "sounds.json"
    if not sounds_json.is_file():
        return {
            "installed": False,
            "library_dir": str(kit_dir),
            "count": 0,
            "categories": [],
            "sounds_by_id": {},
            "guide_path": None,
        }

    key = str(sounds_json.resolve())
    try:
        mtime = sounds_json.stat().st_mtime
    except OSError:
        mtime = 0.0
    cached = _WYZOWL_CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    raw = json.loads(sounds_json.read_text(encoding="utf-8"))
    categories = raw.get("categories") if isinstance(raw.get("categories"), list) else []
    sounds_raw = raw.get("sounds") if isinstance(raw.get("sounds"), list) else []
    sounds_by_id: dict[str, dict[str, Any]] = {}

    for item in sounds_raw:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "").strip()
        rel_file = str(item.get("file") or "").strip()
        if not sid or not rel_file:
            continue
        wav_path = (kit_dir / rel_file).resolve()
        if not wav_path.is_file():
            continue
        sync_obj = item.get("sync") if isinstance(item.get("sync"), dict) else {}
        timing_obj = item.get("timing") if isinstance(item.get("timing"), dict) else {}
        level_obj = item.get("level") if isinstance(item.get("level"), dict) else {}

        sync_at = sync_obj.get("at")
        if sync_at is None:
            sync_at = timing_obj.get("peak", 0.0)
        onset_at = timing_obj.get("onset", timing_obj.get("audible_start", 0.0))

        sounds_by_id[sid] = {
            "id": sid,
            "cue_id": f"wyzowl:{sid}",
            "name": str(item.get("name") or sid),
            "category": str(item.get("category") or ""),
            "path": str(wav_path),
            "file": rel_file,
            "library": "wyzowl_cc0",
            "license": "CC0-1.0",
            "description": str(item.get("description") or ""),
            "character": str(item.get("character") or ""),
            "use_for": [str(x) for x in (item.get("use_for") or []) if str(x).strip()],
            "avoid_for": [str(x) for x in (item.get("avoid_for") or []) if str(x).strip()],
            "tags": [str(x) for x in (item.get("tags") or []) if str(x).strip()],
            "duration_sec": float(item.get("duration") or 0.0),
            "channels": int(item.get("channels") or 2),
            "peak_offset_sec": float(sync_at or 0.0),
            "sync_at_sec": float(sync_at or 0.0),
            "sync_meets": str(sync_obj.get("meets") or "peak"),
            "sync_how": str(sync_obj.get("how") or ""),
            "onset_offset_sec": float(onset_at or 0.0),
            "fits_seconds": item.get("fits_seconds") if isinstance(item.get("fits_seconds"), list) else None,
            "under_voiceover_db": float(item.get("under_voiceover_db")) if item.get("under_voiceover_db") is not None else -3.0,
            "level": level_obj,
            "adapt": item.get("adapt") if isinstance(item.get("adapt"), dict) else {},
            "pairs_with": item.get("pairs_with") if isinstance(item.get("pairs_with"), list) else [],
            "align_default": "peak",
            "default_duck_db": -2.0,
            "loop": False,
        }

    guide_p = kit_dir / "GUIDE.md"
    result = {
        "installed": True,
        "library_dir": str(kit_dir.resolve()),
        "license": str(raw.get("license") or "CC0-1.0"),
        "version": str(raw.get("version") or ""),
        "count": len(sounds_by_id),
        "categories": categories,
        "sounds_by_id": sounds_by_id,
        "guide_path": str(guide_p.resolve()) if guide_p.is_file() else None,
    }
    _WYZOWL_CACHE[key] = (mtime, result)
    return result


def get_wyzowl_sfx(
    sound_id: str,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any] | None:
    """Resolve a `wyzowl:<id>` or bare Wyzowl SFX Kit ID to its CC0 WAV path & sync metadata."""
    if not sound_id or not str(sound_id).strip():
        return None
    raw = str(sound_id).strip()
    if raw.lower().startswith("wyzowl:"):
        raw = raw.split(":", 1)[1].strip()
    raw = raw.removesuffix(".wav")
    cat = load_wyzowl_catalog(data_dir)
    by_id = cat.get("sounds_by_id") or {}
    if raw in by_id:
        return dict(by_id[raw])
    alt = raw.lower().replace("_", "-")
    if alt in by_id:
        return dict(by_id[alt])
    return None


def resolve_sfx_cue(
    cue_id: str,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any] | None:
    """Unified SFX resolver across studio-v4-editorial, studio-v3, AND wyzowl-sfx-kit."""
    if not cue_id or not str(cue_id).strip():
        return None
    text = str(cue_id).strip()
    if text.lower().startswith("wyzowl:"):
        return get_wyzowl_sfx(text, data_dir)
    if text.lower().startswith("editorial:"):
        return get_editorial_sfx(text.split(":", 1)[1].strip(), data_dir)
    ed_hit = get_editorial_sfx(text, data_dir)
    if ed_hit is not None:
        return ed_hit
    hit = get_studio_sfx(text, data_dir)
    if hit is not None:
        return hit
    return get_wyzowl_sfx(text, data_dir)


def _tokenize_sfx_query(query: str) -> tuple[list[str], list[str]]:
    """Tokenize bilingual Arabic/English query into `(raw_tokens, expanded_english_tokens)`."""
    raw = re.findall(r"[\w\u0600-\u06FF-]+", (query or "").lower())
    expanded: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        t = tok.strip().lower()
        if t and len(t) >= 2 and t not in seen:
            seen.add(t)
            expanded.append(t)

    for tok in raw:
        _add(tok)
        # Strip Arabic definite article `ال` for alias lookup
        bare = tok[2:] if tok.startswith("ال") and len(tok) > 3 else tok
        for key in (tok, bare):
            if key in ARABIC_SFX_ALIASES:
                for en in ARABIC_SFX_ALIASES[key]:
                    _add(en)
        if "-" in tok:
            for part in tok.split("-"):
                _add(part)
        if "_" in tok:
            for part in tok.split("_"):
                _add(part)
    return raw, expanded


def choose_sfx_for_moment(
    query: str,
    *,
    category: str | None = None,
    duration_sec: float | None = None,
    under_voiceover: bool = False,
    avoid_terms: Sequence[str] | None = None,
    library: str = "all",
    limit: int = 6,
    text_animation: str | None = None,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any]:
    """Recommend the best real SFX for a visual moment WITH where, why, sync point, and avoid rules.

    Searches `studio-v4-editorial` (24 organic/editorial/writing Foley WAVs),
    `wyzowl-sfx-kit` (320 CC0 48kHz/24-bit WAVs), and `studio-v3` (18 keynote Foley WAVs),
    enforcing text-animation pairing rules when `text_animation` is provided.
    """
    lib_mode = (library or "all").strip().lower()
    if lib_mode not in {"all", "wyzowl", "studio-v3", "studio_v3", "editorial", "studio-v4-editorial", "studio_v4_editorial"}:
        raise ValueError("library must be one of: all, editorial, wyzowl, studio-v3")
    max_results = max(1, min(25, int(limit)))
    cat_filter = (category or "").strip().lower().replace("_", "-")
    raw_tokens, tokens = _tokenize_sfx_query(query)
    avoid_toks = [t.strip().lower() for t in (avoid_terms or ()) if str(t).strip()]
    anim_rule: dict[str, Any] | None = None
    anim_key = (text_animation or "").strip().lower().replace("-", "_")
    if anim_key and anim_key in TEXT_ANIMATION_SFX_RULES:
        anim_rule = TEXT_ANIMATION_SFX_RULES[anim_key]
        avoid_toks.extend(anim_rule.get("avoid_terms") or [])
    if under_voiceover:
        avoid_toks.extend(["speech", "voiceover", "dialogue"])

    wyz = load_wyzowl_catalog(data_dir)
    studio_manifest = load_studio_manifest(data_dir)
    studio_assets = studio_manifest.get("assets") if isinstance(studio_manifest.get("assets"), dict) else {}
    ed_manifest = load_editorial_manifest(data_dir)
    ed_assets = ed_manifest.get("assets") if isinstance(ed_manifest.get("assets"), dict) else {}

    candidates: list[dict[str, Any]] = []

    if lib_mode in {"all", "editorial", "studio-v4-editorial", "studio_v4_editorial"}:
        e_dir = editorial_sfx_dir(data_dir)
        for cid, spec in EDITORIAL_SFX_CATALOG.items():
            wav_p = e_dir / f"{cid}.wav"
            if not wav_p.is_file():
                continue
            m = ed_assets.get(cid) if isinstance(ed_assets.get(cid), dict) else {}
            peak_s = float(m.get("peak_offset_sec") or 0.0)
            dur_s = float(m.get("duration_sec") or spec.get("duration_seconds") or 0.5)
            candidates.append({
                "id": cid,
                "cue_id": cid,
                "name": cid.replace("ed_", "").replace("_", " ").title(),
                "category": str(spec.get("category") or ""),
                "path": str(wav_p.resolve()),
                "library": "studio-v4-editorial",
                "license": "ElevenLabs-Studio-Editorial",
                "description": str(spec.get("description") or ""),
                "character": str(spec.get("prompt") or "")[:140],
                "use_for": list(spec.get("use_for") or [str(spec.get("description") or "")]),
                "avoid_for": list(spec.get("avoid_for") or []),
                "tags": list(spec.get("tags") or [cid, *cid.split("_")]),
                "duration_sec": dur_s,
                "peak_offset_sec": peak_s,
                "sync_at_sec": peak_s,
                "sync_meets": str(spec.get("align_default") or "peak"),
                "sync_how": f"Align acoustic {spec.get('align_default', 'peak')} ({peak_s:.3f}s) onto the visual moment.",
                "onset_offset_sec": float(m.get("onset_offset_sec") or 0.0),
                "fits_seconds": [round(max(0.05, dur_s * 0.4), 3), round(dur_s * 1.5, 3)],
                "under_voiceover_db": float(spec.get("under_voiceover_db") if spec.get("under_voiceover_db") is not None else -18.0),
                "level": {"tier": "soft"},
                "pairs_with": [],
            })

    if lib_mode in {"all", "wyzowl"} and wyz.get("installed"):
        for item in (wyz.get("sounds_by_id") or {}).values():
            candidates.append(item)

    if lib_mode in {"all", "studio-v3", "studio_v3"}:
        s_dir = studio_sfx_dir(data_dir)
        for cid, spec in STUDIO_SFX_CATALOG.items():
            wav_p = s_dir / f"{cid}.wav"
            if not wav_p.is_file():
                continue
            m = studio_assets.get(cid) if isinstance(studio_assets.get(cid), dict) else {}
            peak_s = float(m.get("peak_offset_sec") or 0.0)
            dur_s = float(m.get("duration_sec") or spec.get("duration_seconds") or 0.5)
            candidates.append({
                "id": cid,
                "cue_id": cid,
                "name": cid.replace("_", " ").title(),
                "category": str(spec.get("category") or ""),
                "path": str(wav_p.resolve()),
                "library": "studio-v3",
                "license": "ElevenLabs-Studio",
                "description": str(spec.get("description") or ""),
                "character": str(spec.get("prompt") or "")[:140],
                "use_for": [str(spec.get("description") or ""), STUDIO_SFX_CATEGORIES.get(spec.get("category", ""), "")],
                "avoid_for": [],
                "tags": [cid, *cid.split("_"), *str(spec.get("category") or "").split("_")],
                "duration_sec": dur_s,
                "peak_offset_sec": peak_s,
                "sync_at_sec": peak_s,
                "sync_meets": str(spec.get("align_default") or "peak"),
                "sync_how": f"Align acoustic peak ({peak_s:.3f}s) directly onto the visual hit frame.",
                "onset_offset_sec": float(m.get("onset_offset_sec") or 0.0),
                "fits_seconds": [round(max(0.05, dur_s * 0.5), 3), round(dur_s * 1.4, 3)],
                "under_voiceover_db": float(spec.get("default_duck_db") or -2.5) - 1.5,
                "pairs_with": [],
            })

    scored: list[tuple[float, dict[str, Any]]] = []
    for item in candidates:
        item_cat = str(item.get("category") or "").lower().replace("_", "-")
        if cat_filter and cat_filter not in item_cat:
            continue

        use_text = " ".join(item.get("use_for") or []).lower()
        avoid_text = " ".join(item.get("avoid_for") or []).lower()
        tags_list = [str(t).lower() for t in (item.get("tags") or [])]
        tags_text = " ".join(tags_list)
        name_text = str(item.get("name") or "").lower()
        desc_text = str(item.get("description") or "").lower()
        char_text = str(item.get("character") or "").lower()
        id_text = str(item.get("id") or "").lower()

        score = 0.0
        matched_reasons: list[str] = []
        avoid_warnings: list[str] = []

        if not tokens:
            score = 1.0
        else:
            for tok in tokens:
                hit_local = False
                if tok == id_text or tok == item_cat:
                    score += 6.0
                    hit_local = True
                elif tok in tags_list:
                    score += 4.5
                    hit_local = True
                elif tok in use_text:
                    score += 4.0
                    hit_local = True
                elif tok in name_text or tok in item_cat:
                    score += 3.2
                    hit_local = True
                elif tok in desc_text or tok in char_text or tok in tags_text:
                    score += 2.0
                    hit_local = True
                if hit_local and tok not in matched_reasons:
                    matched_reasons.append(tok)

            if score <= 0.0:
                continue

        # Duration fit bonus/penalty
        fits = item.get("fits_seconds")
        dur_note = ""
        if duration_sec is not None and isinstance(fits, list) and len(fits) == 2:
            lo, hi = float(fits[0]), float(fits[1])
            d = float(duration_sec)
            if lo <= d <= hi:
                score += 2.5
                dur_note = f"duration {d:.2f}s fits ideal window [{lo:.2f}s..{hi:.2f}s]"
            else:
                dist = min(abs(d - lo), abs(d - hi))
                score -= min(2.5, dist * 2.0)
                dur_note = f"duration {d:.2f}s outside ideal [{lo:.2f}s..{hi:.2f}s]"

        # Penalize `avoid_for` collisions strongly (teaches the agent WHEN NOT to place a sound!)
        for atok in avoid_toks:
            if not atok:
                continue
            if atok in avoid_text:
                score -= 8.0
                avoid_warnings.append(f"avoid_for mentions '{atok}'")
            if anim_rule is not None and (atok in id_text or atok in item_cat or atok in tags_list):
                score -= 12.0
                avoid_warnings.append(f"mismatched for text_animation='{anim_key}' (forbids '{atok}')")

        if anim_rule is not None:
            pref = anim_rule.get("preferred_cues") or []
            if item["cue_id"] in pref or item["id"] in pref:
                score += 10.0
                matched_reasons.append(f"text_animation:{anim_key}")

        if under_voiceover:
            tier = str((item.get("level") or {}).get("tier") or "").lower()
            if tier == "soft" or "soft" in id_text:
                score += 2.5
            elif tier == "medium":
                score += 1.0
            elif tier == "hard" or "hard" in id_text:
                score -= 3.5
                avoid_warnings.append("hard intensity under voiceover (prefer softer variant)")

        use_for_top = (item.get("use_for") or [])[:3]
        pairs = item.get("pairs_with") or []
        pair_hint = ""
        if pairs and isinstance(pairs[0], dict):
            pair_hint = f" Pairs well with {pairs[0].get('category', '')}: {pairs[0].get('how', '')}"

        sync_at = float(item.get("sync_at_sec") or 0.0)
        vo_db = float(item.get("under_voiceover_db") if item.get("under_voiceover_db") is not None else -3.0)
        rec_gain = vo_db if under_voiceover else 0.0

        why_en = (
            f"Best for: {', '.join(use_for_top) or item.get('description', '')}. "
            f"Place start at (moment_t - {sync_at:.3f}s) so sync point ({item.get('sync_meets', 'peak')}) hits on frame."
            + (f" ({dur_note}.)" if dur_note else "")
            + pair_hint
        )
        why_ar = (
            f"مناسب لـ: {(' · '.join(use_for_top) if use_for_top else item.get('description', ''))}. "
            f"نقطة التزامن عند {sync_at:.3f}ث (ابدأ الملف قبل اللحظة البصرية بـ {sync_at*1000:.0f}ms)"
            + (f"، وتحت التعليق الصوتي نزّله {vo_db:.0f} dB" if under_voiceover else "")
            + (f" — تنبيه: {', '.join(avoid_warnings)}" if avoid_warnings else ".")
        )

        scored.append((
            score,
            {
                "cue": item["cue_id"],
                "id": item["id"],
                "name": item["name"],
                "library": item["library"],
                "license": item.get("license", ""),
                "category": item["category"],
                "path": item["path"],
                "duration_sec": round(float(item.get("duration_sec") or 0.0), 4),
                "sync_at_sec": round(sync_at, 4),
                "sync_meets": item.get("sync_meets", "peak"),
                "sync_how": item.get("sync_how", ""),
                "fits_seconds": fits,
                "under_voiceover_db": vo_db,
                "recommended_gain_db": rec_gain,
                "use_for": item.get("use_for") or [],
                "avoid_for": item.get("avoid_for") or [],
                "pairs_with": pairs,
                "character": item.get("character", ""),
                "matched_tokens": matched_reasons,
                "avoid_warnings": avoid_warnings,
                "why_en": why_en,
                "why_ar": why_ar,
                "score": round(score, 2),
            },
        ))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["library"] != "studio-v4-editorial", pair[1]["library"] != "wyzowl_cc0", pair[1]["id"]))
    picks = [row for _, row in scored[:max_results]]

    ed_count = len([cid for cid in EDITORIAL_SFX_CATALOG if (editorial_sfx_dir(data_dir) / f"{cid}.wav").is_file()])
    return {
        "ok": True,
        "query": query,
        "text_animation": anim_key or None,
        "text_animation_guidance_ar": anim_rule.get("guidance_ar") if anim_rule else None,
        "expanded_tokens": tokens,
        "under_voiceover": bool(under_voiceover),
        "duration_sec": duration_sec,
        "libraries": {
            "studio_v4_editorial": {"count": ed_count, "catalog_size": len(EDITORIAL_SFX_CATALOG)},
            "wyzowl_cc0": {"installed": bool(wyz.get("installed")), "count": int(wyz.get("count") or 0), "guide_path": wyz.get("guide_path")},
            "studio_v3": {"count": len([cid for cid in STUDIO_SFX_CATALOG if (studio_sfx_dir(data_dir) / f"{cid}.wav").is_file()])},
        },
        "matched_count": len(scored),
        "picks": picks,
    }


def recommend_sfx_for_text_animation(
    animation_type: str,
    *,
    under_voiceover: bool = True,
    used_cues: Sequence[str] | None = None,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any]:
    """Pick the best non-repeating, subtle SFX cue for a specific Arabic text animation archetype."""
    key = (animation_type or "").strip().lower().replace("-", "_")
    if key not in TEXT_ANIMATION_SFX_RULES:
        raise ValueError(f"Unknown text animation {animation_type!r}; choose from {sorted(TEXT_ANIMATION_SFX_RULES)}")
    rule = TEXT_ANIMATION_SFX_RULES[key]
    used_set = {str(u).strip() for u in (used_cues or ()) if str(u).strip()}
    available: list[dict[str, Any]] = []
    for cid in rule["preferred_cues"]:
        resolved = resolve_sfx_cue(cid, data_dir)
        if resolved is not None:
            available.append({
                "cue": resolved.get("cue_id") or cid,
                "path": resolved["path"],
                "already_used": (resolved.get("cue_id") or cid) in used_set or cid in used_set,
                "duration_sec": resolved.get("duration_sec", 0.5),
                "peak_offset_sec": resolved.get("peak_offset_sec", 0.0),
            })
    fresh = [a for a in available if not a["already_used"]]
    chosen = (fresh[0] if fresh else (available[0] if available else None))
    return {
        "ok": chosen is not None,
        "animation_type": key,
        "chosen": chosen,
        "pool": available,
        "avoid_terms": list(rule["avoid_terms"]),
        "recommended_gain_db": float(rule["recommended_gain_db_under_vo"] if under_voiceover else -6.0),
        "max_gain_db": float(rule["max_gain_db_under_vo"] if under_voiceover else 0.0),
        "guidance_ar": rule["guidance_ar"],
    }


def audit_sfx_mix_plan(
    events: Sequence[dict[str, Any]],
    *,
    speech_present: bool = True,
    max_single_cue_repeats: int = 2,
    max_gain_under_speech_db: float = -10.0,
) -> dict[str, Any]:
    """Pre-mix anti-repetition, subtlety, and animation-to-SFX pairing auditor.

    Catches the exact flaws that make videos sound cheap/repetitive:
    1. Consecutive identical non-typing cues.
    2. Overusing the same non-typing cue > `max_single_cue_repeats` times.
    3. Loud SFX overpowering voiceover (> `max_gain_under_speech_db`).
    4. Animation-to-SFX mismatches (e.g., putting a whoosh on a typewriter reveal).
    """
    issues: list[dict[str, Any]] = []
    ordered = sorted(
        [e for e in events if isinstance(e, dict) and (e.get("cue") or e.get("path"))],
        key=lambda e: float(e.get("at", 0.0)),
    )
    cue_counts: dict[str, int] = {}
    prev_non_typing_cue: str | None = None
    prev_non_typing_at: float = -999.0

    def _is_typing_pool(cid: str, ev: dict[str, Any]) -> bool:
        low = cid.lower()
        anim = str(ev.get("text_animation") or "").lower()
        return anim in {"typewriter", "word_stagger"} or any(
            tok in low for tok in ("typewriter_key", "keyboard-letter", "key_tap", "ceramic_tick", "wood_block")
        )

    for idx, ev in enumerate(ordered):
        cid = str(ev.get("cue") or ev.get("path") or "").strip()
        low = cid.lower()
        at = float(ev.get("at", 0.0))
        gain_db = float(ev.get("gain_db", 0.0))
        anim = str(ev.get("text_animation") or "").strip().lower().replace("-", "_")
        is_pool = _is_typing_pool(cid, ev)

        if not is_pool:
            cue_counts[cid] = cue_counts.get(cid, 0) + 1
            if prev_non_typing_cue == cid and (at - prev_non_typing_at) < 12.0:
                issues.append({
                    "kind": "consecutive_duplicate",
                    "severity": "major",
                    "event_index": idx,
                    "at": round(at, 3),
                    "cue": cid,
                    "message": f"Same SFX '{cid}' repeated back-to-back at {prev_non_typing_at:.2f}s and {at:.2f}s — vary texture!",
                })
            prev_non_typing_cue = cid
            prev_non_typing_at = at

        if speech_present and gain_db > float(max_gain_under_speech_db) and not bool(ev.get("climax_exempt", False)):
            issues.append({
                "kind": "too_loud_under_speech",
                "severity": "major",
                "event_index": idx,
                "at": round(at, 3),
                "cue": cid,
                "gain_db": gain_db,
                "message": f"SFX '{cid}' at {at:.2f}s has gain {gain_db:.1f} dB (> {max_gain_under_speech_db:.1f} dB under speech).",
            })

        if anim and anim in TEXT_ANIMATION_SFX_RULES:
            for forbidden in TEXT_ANIMATION_SFX_RULES[anim]["avoid_terms"]:
                if forbidden in low:
                    issues.append({
                        "kind": "animation_mismatch",
                        "severity": "critical",
                        "event_index": idx,
                        "at": round(at, 3),
                        "cue": cid,
                        "text_animation": anim,
                        "message": f"SFX '{cid}' contains forbidden '{forbidden}' for text_animation='{anim}'.",
                    })
                    break

    for cid, cnt in cue_counts.items():
        if cnt > int(max_single_cue_repeats):
            issues.append({
                "kind": "overused_cue",
                "severity": "major",
                "cue": cid,
                "count": cnt,
                "message": f"Non-typing SFX '{cid}' used {cnt} times (cap={max_single_cue_repeats}) — diversify library cues!",
            })

    unique_cues = len({str(e.get("cue") or e.get("path") or "") for e in ordered})
    critical = sum(1 for i in issues if i["severity"] == "critical")
    major = sum(1 for i in issues if i["severity"] == "major")
    return {
        "ok": critical == 0 and major == 0,
        "total_events": len(ordered),
        "unique_cues": unique_cues,
        "diversity_ratio": round(unique_cues / max(1, len(ordered)), 3),
        "critical": critical,
        "major": major,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# AI Ears (`earshot` CLAP + AudioSet Listening & Mix Critique Bridge)
# ---------------------------------------------------------------------------


def find_earshot_python() -> Path | None:
    """Locate the Python interpreter that has `earshot` installed (preferring `.venv-asr`)."""
    candidates: list[Path] = []
    env_py = os.environ.get("SADEQ_EARSHOT_PYTHON")
    if env_py:
        candidates.append(Path(env_py).expanduser())
    candidates.append(ROOT / ".venv-asr" / "bin" / "python")
    which_es = shutil.which("earshot")
    if which_es:
        # Try sibling python next to earshot binary
        candidates.append(Path(which_es).resolve().parent / "python")
        candidates.append(Path(which_es).resolve().parent / "python3")

    for py in candidates:
        if not py.is_file():
            continue
        # Preserve symlink path (NEVER `.resolve()` a venv python binary or Python drops pyvenv.cfg!)
        py_path = Path(os.path.abspath(str(py)))
        try:
            res = subprocess.run(
                [str(py_path), "-c", "import earshot; print(earshot.__file__)"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode == 0 and res.stdout.strip():
                return py_path
        except Exception:
            continue
    return None


def earshot_status(data_dir: os.PathLike | str | None = None) -> dict[str, Any]:
    """Report status of Sadeq Studio's AI Ears (`earshot`), `studio-v4-editorial`, `wyzowl-sfx-kit`, and `studio-v3`."""
    wyz = load_wyzowl_catalog(data_dir)
    s_dir = studio_sfx_dir(data_dir)
    s_count = len([cid for cid in STUDIO_SFX_CATALOG if (s_dir / f"{cid}.wav").is_file()])
    e_dir = editorial_sfx_dir(data_dir)
    e_count = len([cid for cid in EDITORIAL_SFX_CATALOG if (e_dir / f"{cid}.wav").is_file()])
    py = find_earshot_python()
    out: dict[str, Any] = {
        "ok": True,
        "earshot_installed": py is not None,
        "earshot_python": str(py) if py else None,
        "listen_ready": False,
        "models_cached": {},
        "studio_v4_editorial": {
            "count": e_count,
            "catalog_size": len(EDITORIAL_SFX_CATALOG),
            "library_dir": str(e_dir),
        },
        "wyzowl_sfx_kit": {
            "installed": bool(wyz.get("installed")),
            "count": int(wyz.get("count") or 0),
            "library_dir": wyz.get("library_dir"),
        },
        "studio_v3": {
            "count": s_count,
            "library_dir": str(s_dir),
        },
    }
    if py is None:
        return out
    try:
        probe = subprocess.run(
            [str(py), "-c", "import json; from earshot import api; print(json.dumps(api.doctor(load=False)))"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode == 0 and probe.stdout.strip():
            # Parse last JSON line in case of harmless warnings
            lines = [ln for ln in probe.stdout.strip().splitlines() if ln.strip().startswith("{")]
            if lines:
                doc = json.loads(lines[-1])
                out["earshot_version"] = doc.get("earshot")
                out["extras"] = doc.get("extras") or {}
                out["models_cached"] = doc.get("models_cached") or {}
                out["listen_ready"] = bool(
                    (doc.get("extras") or {}).get("listen")
                    and all(bool(v) for v in (doc.get("models_cached") or {}).values())
                    and bool(doc.get("models_cached"))
                )
                out["problems"] = doc.get("problems") or []
    except Exception as exc:
        out["probe_error"] = str(exc)
    return out


_EARSHOT_RUNNER_SCRIPT = r'''
import json, sys
from pathlib import Path
from earshot import api

cfg = json.loads(sys.argv[1])
media = cfg["media_path"]
mode = cfg.get("mode", "full")
video = cfg.get("video_path") or None
out = {"ok": True, "mode": mode, "media_path": media}

if mode in ("describe", "full"):
    out["describe"] = api.describe(media, top=int(cfg.get("top", 6)))
if mode in ("realness", "full"):
    out["realness"] = api.realness(media, ast=bool(cfg.get("use_ast", False)))
if mode in ("critique", "full"):
    out["critique"] = api.critique(media, video=video, use_ast=True, use_realness=True)
if mode == "timeline":
    out["timeline"] = api.timeline(media, video=video, detail=cfg.get("detail", "normal"))
if mode == "match":
    out["match"] = api.match(media, cfg["query"], alts=cfg.get("alts") or None)
if mode == "ab":
    out["ab"] = api.ab(media, cfg["compare_path"], query=cfg.get("query") or None)
if cfg.get("sheet_out_path"):
    sp = Path(cfg["sheet_out_path"]).expanduser().resolve()
    sp.parent.mkdir(parents=True, exist_ok=True)
    tl = out.get("timeline")
    api.sheet(media, str(sp), video=video, tl=tl)
    out["sheet_path"] = str(sp)

print("__EARSHOT_JSON_START__")
print(json.dumps(out, ensure_ascii=False, default=str))
'''


def audit_audio_with_ears(
    media_path: os.PathLike | str,
    *,
    mode: str = "full",
    video_path: os.PathLike | str | None = None,
    query: str | None = None,
    alts: Sequence[str] | None = None,
    compare_path: os.PathLike | str | None = None,
    sheet_out_path: os.PathLike | str | None = None,
    use_ast: bool = False,
    detail: str = "normal",
    top: int = 6,
    timeout: float = 240.0,
) -> dict[str, Any]:
    """Listen to any local audio/video file strictly read-only using Sadeq Studio's AI Ears (`earshot`).

    Runs inside ONE warm `.venv-asr` process so CLAP + AudioSet load once even for `mode="full"`.
    Supported modes: `full` (`describe` + `realness` + `critique`), `describe`, `realness`,
    `critique`, `timeline`, `match` (requires `query`), `ab` (requires `compare_path`).
    """
    valid_modes = {"full", "describe", "realness", "critique", "timeline", "match", "ab"}
    m = (mode or "full").strip().lower()
    if m not in valid_modes:
        raise ValueError(f"Unsupported earshot mode {mode!r}; choose from {sorted(valid_modes)}")

    target = Path(media_path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Audio/video file not found: {target}")
    if m == "match" and not (query and str(query).strip()):
        raise ValueError("query is required for mode='match'")
    if m == "ab":
        if not compare_path:
            raise ValueError("compare_path is required for mode='ab'")
        cmp_p = Path(compare_path).expanduser().resolve()
        if not cmp_p.is_file():
            raise FileNotFoundError(f"Compare file not found: {cmp_p}")
    else:
        cmp_p = None

    py = find_earshot_python()
    if py is None:
        return {
            "ok": False,
            "available": False,
            "error": (
                "Earshot AI Ears is not installed in .venv-asr. "
                "Install with: .venv-asr/bin/python -m pip install 'earshot[listen,measure,images] @ git+https://github.com/Leonxlnx/earshot'"
            ),
        }

    vid_resolved = str(Path(video_path).expanduser().resolve()) if video_path else None
    if vid_resolved is None and target.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"}:
        vid_resolved = str(target)

    payload = {
        "media_path": str(target),
        "mode": m,
        "video_path": vid_resolved,
        "query": str(query).strip() if query else None,
        "alts": [str(a) for a in (alts or ()) if str(a).strip()],
        "compare_path": str(cmp_p) if cmp_p else None,
        "sheet_out_path": str(Path(sheet_out_path).expanduser().resolve()) if sheet_out_path else None,
        "use_ast": bool(use_ast),
        "detail": str(detail or "normal"),
        "top": max(1, min(15, int(top))),
    }

    proc = subprocess.run(
        [str(py), "-c", _EARSHOT_RUNNER_SCRIPT, json.dumps(payload, ensure_ascii=False)],
        capture_output=True,
        text=True,
        timeout=float(timeout),
    )
    marker = "__EARSHOT_JSON_START__"
    if proc.returncode != 0 or marker not in (proc.stdout or ""):
        err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-1000:]
        raise RuntimeError(f"Earshot listening audit failed: {err}")

    raw_json = proc.stdout.split(marker, 1)[1].strip()
    data = json.loads(raw_json)

    # Extract concise Arabic/English executive summary for agents & Sadeq
    parts_ar: list[str] = []
    real_obj = data.get("realness")
    if isinstance(real_obj, dict):
        p_real = real_obj.get("p_real") or real_obj.get("score")
        verd = real_obj.get("verdict") or real_obj.get("label") or ""
        if isinstance(p_real, (int, float)):
            parts_ar.append(f"واقعية الصوت: {round(float(p_real) * 100.0, 1)}% ({verd})")
    crit_obj = data.get("critique")
    if isinstance(crit_obj, dict):
        verdict_c = crit_obj.get("verdict") or crit_obj.get("summary") or ""
        if verdict_c:
            parts_ar.append(f"تقييم الميكس: {verdict_c}")
    desc_obj = data.get("describe")
    if isinstance(desc_obj, dict):
        top_tags = desc_obj.get("tags") or desc_obj.get("top") or []
        if isinstance(top_tags, list) and top_tags:
            names = []
            for t in top_tags[:4]:
                if isinstance(t, dict):
                    names.append(str(t.get("term") or t.get("label") or t.get("tag") or ""))
                elif isinstance(t, (list, tuple)) and t:
                    names.append(str(t[0]))
                else:
                    names.append(str(t))
            names = [n for n in names if n]
            if names:
                parts_ar.append(f"شنو تسمع الأذن: {', '.join(names)}")

    data["available"] = True
    data["summary_ar"] = " · ".join(parts_ar) if parts_ar else "تم فحص الصوت بأذن Earshot بنجاح."
    return data


def _prompt_hash(spec: dict[str, Any]) -> str:
    sig = json.dumps(
        {
            "prompt": spec.get("prompt", ""),
            "duration_seconds": spec.get("duration_seconds"),
            "prompt_influence": spec.get("prompt_influence"),
            "loop": bool(spec.get("loop", False)),
            "model_id": el.DEFAULT_SFX_MODEL,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]


def _decode_to_stereo_f32(path: os.PathLike | str, sample_rate: int = STUDIO_SAMPLE_RATE) -> tuple[array.array, int]:
    """Decode any audio file strictly read-only into interleaved stereo float32 (`array('f')`)."""
    ffmpeg = _find_bin("ffmpeg", "SADEQ_FFMPEG")
    cmd = [
        ffmpeg, "-nostdin", "-v", "error",
        "-i", str(Path(path).expanduser().resolve()),
        "-vn", "-sn", "-dn",
        "-ac", "2",
        "-ar", str(int(sample_rate)),
        "-f", "f32le",
        "-acodec", "pcm_f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-600:]
        raise RuntimeError(f"FFmpeg decode failed for {path}: {err}")
    buf = array.array("f")
    raw = proc.stdout
    usable = (len(raw) // 8) * 8  # stereo float32 = 8 bytes/frame
    buf.frombytes(raw[:usable])
    return buf, len(buf) // 2


def _probe_audio_stream(path: os.PathLike | str) -> dict[str, Any]:
    ffprobe = _find_bin("ffprobe", "SADEQ_FFPROBE")
    cmd = [
        ffprobe, "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample,duration",
        "-of", "json",
        str(Path(path).expanduser().resolve()),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        return {}
    try:
        parsed = json.loads(proc.stdout or "{}")
        streams = parsed.get("streams") or []
        return dict(streams[0]) if streams else {}
    except Exception:
        return {}


def _radix2_fft(re_vals: list[float], im_vals: list[float]) -> None:
    """In-place Cooley-Tukey radix-2 FFT (power-of-two length, zero dependencies)."""
    n = len(re_vals)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            re_vals[i], re_vals[j] = re_vals[j], re_vals[i]
            im_vals[i], im_vals[j] = im_vals[j], im_vals[i]
    length = 2
    while length <= n:
        ang = -math.tau / length
        wlen_r = math.cos(ang)
        wlen_i = math.sin(ang)
        half = length >> 1
        for i in range(0, n, length):
            wr = 1.0
            wi = 0.0
            for k in range(half):
                u_r = re_vals[i + k]
                u_i = im_vals[i + k]
                v_r = re_vals[i + k + half] * wr - im_vals[i + k + half] * wi
                v_i = re_vals[i + k + half] * wi + im_vals[i + k + half] * wr
                re_vals[i + k] = u_r + v_r
                im_vals[i + k] = u_i + v_i
                re_vals[i + k + half] = u_r - v_r
                im_vals[i + k + half] = u_i - v_i
                nxt_r = wr * wlen_r - wi * wlen_i
                wi = wr * wlen_i + wi * wlen_r
                wr = nxt_r
        length <<= 1


def _spectral_metrics_around_frame(
    samples: array.array,
    n_frames: int,
    center_frame: int,
    sample_rate: int = STUDIO_SAMPLE_RATE,
    fft_size: int = 1024,
) -> tuple[float, float]:
    """Compute spectral centroid (Hz) and Wiener spectral flatness (0..1) around transient."""
    if n_frames < 32:
        return 0.0, 0.0
    start = max(0, min(n_frames - fft_size, center_frame - fft_size // 4))
    re_v = [0.0] * fft_size
    im_v = [0.0] * fft_size
    avail = min(fft_size, n_frames - start)
    denom = max(1, fft_size - 1)
    for i in range(avail):
        idx = (start + i) * 2
        mono = 0.5 * (samples[idx] + samples[idx + 1])
        win = 0.5 * (1.0 - math.cos(math.tau * i / denom))
        re_v[i] = mono * win
    _radix2_fft(re_v, im_v)

    half = fft_size // 2
    df = sample_rate / float(fft_size)
    num = 0.0
    den = 0.0
    log_sum = 0.0
    pow_sum = 0.0
    bins = 0
    for k in range(1, half):
        mag2 = re_v[k] * re_v[k] + im_v[k] * im_v[k]
        mag = math.sqrt(mag2)
        freq = k * df
        if 30.0 <= freq <= 18000.0:
            num += freq * mag
            den += mag
            log_sum += math.log(mag2 + 1e-18)
            pow_sum += mag2
            bins += 1
    centroid = (num / den) if den > 1e-12 else 0.0
    if bins > 0 and pow_sum > 1e-18:
        geom = math.exp(log_sum / bins)
        arith = pow_sum / bins
        flatness = max(0.0, min(1.0, geom / arith))
    else:
        flatness = 0.0
    return round(centroid, 1), round(flatness, 4)


def measure_acoustic_peak(
    audio_path: os.PathLike | str,
    *,
    window_ms: float = 5.0,
    sample_rate: int = STUDIO_SAMPLE_RATE,
) -> dict[str, Any]:
    """Measure exact perceptual acoustic attack peak (`peak_offset_sec`) and spectral stats.

    Uses a `window_ms` (default 5 ms) sliding RMS energy envelope at 1 ms hop
    refined to the instantaneous peak inside the winning transient window so
    downstream mixing aligns hits to their true physical impact within `±1 ms`.
    """
    p = Path(audio_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Audio file not found: {p}")

    samples, n_frames = _decode_to_stereo_f32(p, sample_rate=sample_rate)
    if n_frames <= 0:
        raise ValueError(f"Decoded empty audio from {p}")

    # Prefix sum of stereo energy per frame: E[i] = 0.5*(L^2 + R^2)
    prefix = array.array("d", [0.0]) * (n_frames + 1)
    acc = 0.0
    max_abs = 0.0
    for i in range(n_frames):
        l_val = samples[i * 2]
        r_val = samples[i * 2 + 1]
        al = abs(l_val)
        ar = abs(r_val)
        if al > max_abs:
            max_abs = al
        if ar > max_abs:
            max_abs = ar
        acc += 0.5 * (l_val * l_val + r_val * r_val)
        prefix[i + 1] = acc

    win_frames = max(16, int(round(sample_rate * max(1.0, float(window_ms)) / 1000.0)))
    hop_frames = max(8, int(round(sample_rate * 0.001)))  # 1 ms hop
    half_win = win_frames // 2

    env_rms: list[float] = []
    env_centers: list[int] = []
    best_env = -1.0
    best_idx = 0

    for center in range(0, n_frames, hop_frames):
        lo = max(0, center - half_win)
        hi = min(n_frames, lo + win_frames)
        span = max(1, hi - lo)
        mean_e = (prefix[hi] - prefix[lo]) / span
        rms = math.sqrt(max(0.0, mean_e))
        if rms > best_env:
            best_env = rms
            best_idx = len(env_rms)
        env_rms.append(rms)
        env_centers.append(center)

    # Refine inside `[peak_center - win_frames, peak_center + half_win]` so sharp
    # asymmetric attacks aren't biased late by the trailing half of the coarse window.
    peak_center = env_centers[best_idx] if env_centers else 0
    refine_lo = max(0, peak_center - win_frames)
    refine_hi = min(n_frames, peak_center + half_win + 1)

    # First locate fine 2 ms RMS peak inside the winning transient neighborhood
    fine_win = max(12, int(round(sample_rate * 0.002)))
    fine_half = fine_win // 2
    fine_hop = max(4, int(round(sample_rate * 0.00025)))  # 0.25 ms grid
    best_fine_e = -1.0
    best_fine_frame = peak_center
    for c in range(refine_lo, refine_hi, fine_hop):
        lo = max(0, c - fine_half)
        hi = min(n_frames, lo + fine_win)
        e = (prefix[hi] - prefix[lo]) / max(1, hi - lo)
        if e > best_fine_e:
            best_fine_e = e
            best_fine_frame = c

    # Snap to the exact max-amplitude sample within ±1.25 ms of the fine RMS peak
    snap_rad = max(8, int(round(sample_rate * 0.00125)))
    snap_lo = max(refine_lo, best_fine_frame - snap_rad)
    snap_hi = min(refine_hi, best_fine_frame + snap_rad + 1)
    best_local_amp = -1.0
    best_sample_frame = best_fine_frame
    for f in range(snap_lo, snap_hi):
        amp = max(abs(samples[f * 2]), abs(samples[f * 2 + 1]))
        if amp > best_local_amp:
            best_local_amp = amp
            best_sample_frame = f

    peak_offset_sec = best_sample_frame / float(sample_rate)

    # Onset: earliest 1 ms bin crossing -20 dB (10%) of peak RMS envelope
    onset_thresh = best_env * 0.10
    onset_frame = 0
    for idx, val in enumerate(env_rms):
        if val >= onset_thresh:
            onset_frame = env_centers[idx]
            break
    onset_offset_sec = onset_frame / float(sample_rate)

    # Active RMS (exclude frames below -50 dBFS silence floor)
    floor_rms = 10.0 ** (-50.0 / 20.0)
    active_e = [r * r for r in env_rms if r >= floor_rms]
    if active_e:
        active_rms = math.sqrt(sum(active_e) / len(active_e))
    else:
        active_rms = math.sqrt(max(0.0, acc / max(1, n_frames)))

    peak_dbfs = 20.0 * math.log10(max(1e-9, max_abs))
    rms_dbfs = 20.0 * math.log10(max(1e-9, active_rms))
    centroid_hz, flatness = _spectral_metrics_around_frame(
        samples, n_frames, best_sample_frame, sample_rate=sample_rate
    )

    stream = _probe_audio_stream(p)
    raw_bps = stream.get("bits_per_sample") or stream.get("bits_per_raw_sample") or 0
    try:
        bit_depth = int(raw_bps) if int(raw_bps) > 0 else None
    except (TypeError, ValueError):
        bit_depth = None

    return {
        "duration_sec": round(n_frames / float(sample_rate), 6),
        "peak_offset_sec": round(peak_offset_sec, 6),
        "peak_offset_ms": round(peak_offset_sec * 1000.0, 2),
        "onset_offset_sec": round(onset_offset_sec, 6),
        "onset_offset_ms": round(onset_offset_sec * 1000.0, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "rms_dbfs": round(rms_dbfs, 2),
        "spectral_centroid_hz": centroid_hz,
        "spectral_flatness": flatness,
        "sample_rate": int(stream.get("sample_rate") or sample_rate),
        "channels": int(stream.get("channels") or STUDIO_CHANNELS),
        "codec": str(stream.get("codec_name") or ""),
        "bit_depth": bit_depth,
    }


def measure_loudness(audio_path: os.PathLike | str) -> dict[str, Any]:
    """Measure true EBU R128 loudness (`integrated_lufs`, `true_peak_dbtp`, `lra_lu`)."""
    ffmpeg = _find_bin("ffmpeg", "SADEQ_FFMPEG")
    p = Path(audio_path).expanduser().resolve()
    cmd = [
        ffmpeg, "-nostdin", "-hide_banner",
        "-i", str(p),
        "-vn",
        "-af", "ebur128=peak=true",
        "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    log = proc.stderr or ""
    m_i = _EBUR_I_RE.search(log)
    m_lra = _EBUR_LRA_RE.search(log)
    m_tp = _EBUR_TPK_RE.search(log)
    return {
        "integrated_lufs": round(float(m_i.group(1)), 2) if m_i else None,
        "lra_lu": round(float(m_lra.group(1)), 2) if m_lra else None,
        "true_peak_dbtp": round(float(m_tp.group(1)), 2) if m_tp else None,
    }


def convert_to_studio_wav(
    src_path: os.PathLike | str,
    dst_path: os.PathLike | str,
    *,
    sample_rate: int = STUDIO_SAMPLE_RATE,
    peak_dbfs: float = STUDIO_PEAK_HEADROOM_DBFS,
    edge_fade_ms: float = 2.0,
) -> Path:
    """Convert any source audio cleanly into `48 kHz stereo pcm_s24le` WAV.

    Removes subsonic DC offset (`highpass=f=18:poles=2`), applies linear peak
    normalization to `peak_dbfs` (preserving 100% of original transient dynamics),
    and adds micro edge fades so there are zero boundary clicks.
    """
    ffmpeg = _find_bin("ffmpeg", "SADEQ_FFMPEG")
    src = Path(src_path).expanduser().resolve()
    dst = Path(dst_path).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    # First pass: measure current max volume cleanly
    vol_cmd = [
        ffmpeg, "-nostdin", "-hide_banner",
        "-i", str(src),
        "-vn",
        "-af", "highpass=f=18:poles=2,volumedetect",
        "-f", "null", "-",
    ]
    vol_proc = subprocess.run(vol_cmd, capture_output=True, text=True, timeout=60)
    m_max = _MAX_VOL_RE.search(vol_proc.stderr or "")
    gain_db = 0.0
    if m_max:
        cur_peak = float(m_max.group(1))
        if math.isfinite(cur_peak) and cur_peak > -75.0:
            gain_db = max(-24.0, min(24.0, float(peak_dbfs) - cur_peak))

    # Probe duration for micro fade-out
    stream = _probe_audio_stream(src)
    dur_s = float(stream.get("duration") or 0.0)
    fade_s = max(0.0, float(edge_fade_ms) / 1000.0)

    filters = [
        "highpass=f=18:poles=2",
        f"aresample={int(sample_rate)}:resampler=soxr:precision=28",
        "aformat=channel_layouts=stereo",
    ]
    if abs(gain_db) > 0.02:
        filters.append(f"volume={gain_db:.3f}dB")
    if fade_s > 0.0 and dur_s > fade_s * 3.0:
        filters.append(f"afade=t=in:st=0:d={fade_s:.4f}:curve=hsin")
        filters.append(f"afade=t=out:st={max(0.0, dur_s - fade_s):.4f}:d={fade_s:.4f}:curve=hsin")

    tmp = dst.parent / f".tmp_{uuid.uuid4().hex}_{dst.name}"
    try:
        enc_cmd = [
            ffmpeg, "-nostdin", "-v", "error", "-y",
            "-i", str(src),
            "-vn", "-sn", "-dn",
            "-af", ",".join(filters),
            "-ar", str(int(sample_rate)),
            "-ac", "2",
            "-c:a", "pcm_s24le",
            str(tmp),
        ]
        res = subprocess.run(enc_cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 44:
            # Fallback without soxr if ffmpeg build omits libsoxr
            filters_fb = [
                f.replace(":resampler=soxr:precision=28", "") for f in filters
            ]
            enc_cmd_fb = [
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-i", str(src),
                "-vn", "-sn", "-dn",
                "-af", ",".join(filters_fb),
                "-ar", str(int(sample_rate)),
                "-ac", "2",
                "-c:a", "pcm_s24le",
                str(tmp),
            ]
            res2 = subprocess.run(enc_cmd_fb, capture_output=True, text=True, timeout=120)
            if res2.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 44:
                err = (res2.stderr or res.stderr or "")[-600:]
                raise RuntimeError(f"FFmpeg studio WAV conversion failed: {err}")
        tmp.replace(dst)
        return dst
    finally:
        tmp.unlink(missing_ok=True)


def _find_reusable_pack_wav(data_dir: Path, cue_id: str) -> Path | None:
    """Look for a matching pre-existing cue WAV under `<data_dir>/sfx-packs/`."""
    packs_root = data_dir / "sfx-packs"
    if not packs_root.is_dir():
        return None
    target_names = {f"{cue_id}.wav", f"{cue_id.lower()}.wav"}
    try:
        for candidate in packs_root.rglob("*.wav"):
            if candidate.name.lower() in target_names and candidate.is_file() and candidate.stat().st_size > 1024:
                return candidate.resolve()
    except OSError:
        return None
    return None


def load_studio_manifest(data_dir: os.PathLike | str | None = None) -> dict[str, Any]:
    """Load `<SADEQ_DATA_DIR>/sfx-library/studio-v3/manifest.json` if present."""
    m_path = studio_sfx_dir(data_dir) / "manifest.json"
    if not m_path.is_file():
        return {}
    try:
        data = json.loads(m_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_editorial_manifest(data_dir: os.PathLike | str | None = None) -> dict[str, Any]:
    """Load `<SADEQ_DATA_DIR>/sfx-library/studio-v4-editorial/manifest.json` if present."""
    m_path = editorial_sfx_dir(data_dir) / "manifest.json"
    if not m_path.is_file():
        return {}
    try:
        data = json.loads(m_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get_editorial_sfx(
    cue_id: str,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any] | None:
    """Resolve any `studio-v4-editorial` cue ID to its cached 48kHz/24-bit WAV & acoustic metadata."""
    if not cue_id or not str(cue_id).strip():
        return None
    norm = str(cue_id).strip().lower().replace("-", "_").replace(".wav", "")
    lib_dir = editorial_sfx_dir(data_dir)
    if not lib_dir.is_dir():
        return None
    wav_path = lib_dir / f"{norm}.wav"
    if not (wav_path.is_file() and wav_path.stat().st_size >= 44):
        return None
    manifest = load_editorial_manifest(data_dir)
    assets = manifest.get("assets") if isinstance(manifest.get("assets"), dict) else {}
    meta = dict(assets.get(norm) or {})
    meta.setdefault("cue_id", norm)
    meta["path"] = str(wav_path.resolve())
    meta["library"] = "studio-v4-editorial"
    if norm in EDITORIAL_SFX_CATALOG:
        spec = EDITORIAL_SFX_CATALOG[norm]
        meta.setdefault("category", spec["category"])
        meta.setdefault("align_default", spec.get("align_default", "peak"))
        meta.setdefault("default_duck_db", spec.get("default_duck_db", -1.2))
        meta.setdefault("under_voiceover_db", spec.get("under_voiceover_db", -18.0))
        meta.setdefault("loop", bool(spec.get("loop", False)))
    if meta.get("peak_offset_sec") is None:
        meta.update(measure_acoustic_peak(wav_path))
    return meta


def get_studio_sfx(
    cue_id: str,
    data_dir: os.PathLike | str | None = None,
) -> dict[str, Any] | None:
    """Resolve any studio-v3 cue ID or legacy canonical alias to its cached metadata & path."""
    if not cue_id or not str(cue_id).strip():
        return None
    norm = str(cue_id).strip().lower().replace("-", "_").replace(".wav", "")
    lib_dir = studio_sfx_dir(data_dir)
    if not lib_dir.is_dir():
        return None

    candidates: list[str] = [norm]
    if norm in CANONICAL_TO_STUDIO_V3:
        candidates.extend(CANONICAL_TO_STUDIO_V3[norm])
    manifest = load_studio_manifest(data_dir)
    assets = manifest.get("assets") if isinstance(manifest.get("assets"), dict) else {}

    for cid in candidates:
        wav_path = lib_dir / f"{cid}.wav"
        if wav_path.is_file() and wav_path.stat().st_size >= 44:
            meta = dict(assets.get(cid) or {})
            meta.setdefault("cue_id", cid)
            meta["path"] = str(wav_path.resolve())
            if cid in STUDIO_SFX_CATALOG:
                meta.setdefault("category", STUDIO_SFX_CATALOG[cid]["category"])
                meta.setdefault("align_default", STUDIO_SFX_CATALOG[cid].get("align_default", "peak"))
                meta.setdefault("default_duck_db", STUDIO_SFX_CATALOG[cid].get("default_duck_db", -2.5))
                meta.setdefault("loop", bool(STUDIO_SFX_CATALOG[cid].get("loop", False)))
            if meta.get("peak_offset_sec") is None:
                measured = measure_acoustic_peak(wav_path)
                meta.update(measured)
            return meta
    return None


def ensure_studio_sfx_pack(
    data_dir: os.PathLike | str | None = None,
    *,
    cues: Sequence[str] | None = None,
    force_regenerate: bool = False,
    reuse_packs: bool = True,
    output_format: str = el.DEFAULT_SFX_HQ_OUTPUT_FORMAT,
    max_workers: int = 3,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Ensure all (or selected) studio-v3 ElevenLabs Foley WAVs exist and are indexed.

    Persists strictly under `<SADEQ_DATA_DIR>/sfx-library/studio-v3/` (never inside
    the repo workspace). Every WAV is converted to 48 kHz stereo `pcm_s24le` and
    measured for exact `peak_offset_sec` saved in `manifest.json`.
    """
    resolved_data = resolve_data_dir(data_dir)
    lib_dir = resolved_data / "sfx-library" / STUDIO_SFX_LIBRARY_VERSION
    staging_dir = lib_dir / ".staging"
    lib_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    selected = list(cues) if cues is not None else list(STUDIO_SFX_CATALOG.keys())
    unknown = [c for c in selected if c not in STUDIO_SFX_CATALOG]
    if unknown:
        raise ValueError(f"Unknown studio-v3 SFX cue(s): {', '.join(unknown)}")

    existing_manifest = load_studio_manifest(resolved_data)
    existing_assets: dict[str, dict[str, Any]] = (
        dict(existing_manifest.get("assets"))
        if isinstance(existing_manifest.get("assets"), dict)
        else {}
    )

    generated: list[str] = []
    reused: list[str] = []
    cached: list[str] = []
    to_generate: list[str] = []
    assets_out: dict[str, dict[str, Any]] = dict(existing_assets)

    for cue_id in selected:
        spec = STUDIO_SFX_CATALOG[cue_id]
        wav_path = lib_dir / f"{cue_id}.wav"
        p_hash = _prompt_hash(spec)
        prev = existing_assets.get(cue_id) or {}

        if (
            not force_regenerate
            and wav_path.is_file()
            and wav_path.stat().st_size > 1024
            and prev.get("prompt_hash") == p_hash
            and prev.get("peak_offset_sec") is not None
            and prev.get("bit_depth") == STUDIO_BIT_DEPTH
        ):
            entry = dict(prev)
            entry["path"] = str(wav_path.resolve())
            entry["file"] = wav_path.name
            assets_out[cue_id] = entry
            cached.append(cue_id)
            continue

        # Check existing <data_dir>/sfx-packs/ for matching cue WAV when reuse_packs=True
        if not force_regenerate and reuse_packs:
            pack_hit = _find_reusable_pack_wav(resolved_data, cue_id)
            if pack_hit is not None:
                convert_to_studio_wav(pack_hit, wav_path)
                metrics = measure_acoustic_peak(wav_path)
                assets_out[cue_id] = {
                    "cue_id": cue_id,
                    "file": wav_path.name,
                    "path": str(wav_path.resolve()),
                    "category": spec["category"],
                    "category_label": STUDIO_SFX_CATEGORIES.get(spec["category"], spec["category"]),
                    "description": spec["description"],
                    "source": "sfx_pack_reuse",
                    "source_path": str(pack_hit),
                    "provider": "SadeqPack",
                    "model_id": None,
                    "prompt": spec["prompt"],
                    "prompt_hash": p_hash,
                    "loop": bool(spec.get("loop", False)),
                    "align_default": spec.get("align_default", "peak"),
                    "default_duck_db": spec.get("default_duck_db", -2.5),
                    "bytes": wav_path.stat().st_size,
                    **metrics,
                }
                reused.append(cue_id)
                continue

        to_generate.append(cue_id)

    def _build_one(cue_id: str) -> tuple[str, dict[str, Any]]:
        spec = STUDIO_SFX_CATALOG[cue_id]
        wav_path = lib_dir / f"{cue_id}.wav"
        ext = el.extension_for_output_format(output_format)
        raw_stage = staging_dir / f"{cue_id}_{uuid.uuid4().hex[:8]}{ext}"
        last_exc: Exception | None = None
        gen_res: dict[str, Any] | None = None

        for attempt in range(3):
            try:
                gen_res = el.generate_sfx(
                    spec["prompt"],
                    out_path=raw_stage,
                    duration_seconds=spec.get("duration_seconds"),
                    prompt_influence=spec.get("prompt_influence"),
                    loop=bool(spec.get("loop", False)),
                    model_id=el.DEFAULT_SFX_MODEL,
                    output_format=output_format,
                    allow_format_fallback=True,
                    allowed_root=lib_dir,
                    timeout=180.0,
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                raw_stage.unlink(missing_ok=True)
                msg = str(exc).lower()
                if attempt < 2 and any(k in msg for k in ("429", "rate", "timeout", "502", "503", "504", "temporar")):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise

        if last_exc is not None or gen_res is None:
            raise RuntimeError(f"Failed generating SFX {cue_id}: {last_exc}")

        try:
            convert_to_studio_wav(raw_stage, wav_path)
        finally:
            raw_stage.unlink(missing_ok=True)

        metrics = measure_acoustic_peak(wav_path)
        entry = {
            "cue_id": cue_id,
            "file": wav_path.name,
            "path": str(wav_path.resolve()),
            "category": spec["category"],
            "category_label": STUDIO_SFX_CATEGORIES.get(spec["category"], spec["category"]),
            "description": spec["description"],
            "source": "elevenlabs_generated",
            "provider": "ElevenLabs",
            "model_id": gen_res.get("model_id") or el.DEFAULT_SFX_MODEL,
            "raw_output_format": gen_res.get("output_format") or output_format,
            "prompt": spec["prompt"],
            "prompt_hash": _prompt_hash(spec),
            "duration_requested_sec": spec.get("duration_seconds"),
            "prompt_influence": spec.get("prompt_influence"),
            "loop": bool(spec.get("loop", False)),
            "align_default": spec.get("align_default", "peak"),
            "default_duck_db": spec.get("default_duck_db", -2.5),
            "bytes": wav_path.stat().st_size,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            **metrics,
        }
        return cue_id, entry

    if to_generate:
        workers = max(1, min(int(max_workers), len(to_generate)))
        if workers == 1:
            for idx, cid in enumerate(to_generate, 1):
                _, entry = _build_one(cid)
                assets_out[cid] = entry
                generated.append(cid)
                if progress_cb:
                    progress_cb({"cue_id": cid, "done": idx, "total": len(to_generate)})
        else:
            done_count = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_build_one, cid): cid for cid in to_generate}
                for fut in as_completed(futs):
                    cid, entry = fut.result()
                    assets_out[cid] = entry
                    generated.append(cid)
                    done_count += 1
                    if progress_cb:
                        progress_cb({"cue_id": cid, "done": done_count, "total": len(to_generate)})

    # Clean empty staging dir
    try:
        if staging_dir.is_dir() and not any(staging_dir.iterdir()):
            staging_dir.rmdir()
    except OSError:
        pass

    # Persist manifest.json atomically
    ordered_assets: dict[str, dict[str, Any]] = {}
    for cid in STUDIO_SFX_CATALOG:
        if cid in assets_out:
            ordered_assets[cid] = assets_out[cid]
    for cid, meta in assets_out.items():
        if cid not in ordered_assets:
            ordered_assets[cid] = meta

    manifest_doc: dict[str, Any] = {
        "schema_version": "1.0",
        "library_version": STUDIO_SFX_LIBRARY_VERSION,
        "provider": "ElevenLabs",
        "model_id": el.DEFAULT_SFX_MODEL,
        "format": {
            "sample_rate": STUDIO_SAMPLE_RATE,
            "channels": STUDIO_CHANNELS,
            "codec": "pcm_s24le",
            "bit_depth": STUDIO_BIT_DEPTH,
            "peak_headroom_dbfs": STUDIO_PEAK_HEADROOM_DBFS,
        },
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(ordered_assets),
        "categories": STUDIO_SFX_CATEGORIES,
        "canonical_mapping": {k: list(v) for k, v in CANONICAL_TO_STUDIO_V3.items()},
        "assets": ordered_assets,
    }

    manifest_path = lib_dir / "manifest.json"
    tmp_manifest = lib_dir / f".tmp_{uuid.uuid4().hex}_manifest.json"
    try:
        tmp_manifest.write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp_manifest.replace(manifest_path)
    finally:
        tmp_manifest.unlink(missing_ok=True)

    return {
        "ok": True,
        "library_dir": str(lib_dir.resolve()),
        "manifest_path": str(manifest_path.resolve()),
        "count": len(ordered_assets),
        "generated": generated,
        "reused": reused,
        "cached": cached,
        "assets": ordered_assets,
    }


def ensure_editorial_sfx_pack(
    data_dir: os.PathLike | str | None = None,
    *,
    cues: Sequence[str] | None = None,
    force_regenerate: bool = False,
    output_format: str = el.DEFAULT_SFX_HQ_OUTPUT_FORMAT,
    max_workers: int = 4,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Build & cache Sadeq Studio's 24-cue `studio-v4-editorial` organic Foley library.

    Writes 48 kHz stereo 24-bit WAVs (`pcm_s24le`) and exact `peak_offset_sec`
    into `<SADEQ_DATA_DIR>/sfx-library/studio-v4-editorial/manifest.json`.
    """
    resolved_data = resolve_data_dir(data_dir)
    lib_dir = resolved_data / "sfx-library" / STUDIO_EDITORIAL_LIBRARY_VERSION
    staging_dir = lib_dir / ".staging"
    lib_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    selected = list(cues) if cues is not None else list(EDITORIAL_SFX_CATALOG.keys())
    unknown = [c for c in selected if c not in EDITORIAL_SFX_CATALOG]
    if unknown:
        raise ValueError(f"Unknown editorial SFX cue(s): {', '.join(unknown)}")

    existing_manifest = load_editorial_manifest(resolved_data)
    existing_assets: dict[str, dict[str, Any]] = (
        dict(existing_manifest.get("assets"))
        if isinstance(existing_manifest.get("assets"), dict)
        else {}
    )

    generated: list[str] = []
    cached: list[str] = []
    to_generate: list[str] = []
    assets_out: dict[str, dict[str, Any]] = dict(existing_assets)

    for cue_id in selected:
        spec = EDITORIAL_SFX_CATALOG[cue_id]
        wav_path = lib_dir / f"{cue_id}.wav"
        p_hash = _prompt_hash(spec)
        prev = existing_assets.get(cue_id) or {}
        if (
            not force_regenerate
            and wav_path.is_file()
            and wav_path.stat().st_size > 1024
            and prev.get("prompt_hash") == p_hash
            and prev.get("peak_offset_sec") is not None
            and prev.get("bit_depth") == STUDIO_BIT_DEPTH
        ):
            entry = dict(prev)
            entry["path"] = str(wav_path.resolve())
            entry["file"] = wav_path.name
            assets_out[cue_id] = entry
            cached.append(cue_id)
            continue
        to_generate.append(cue_id)

    def _build_one(cue_id: str) -> tuple[str, dict[str, Any]]:
        spec = EDITORIAL_SFX_CATALOG[cue_id]
        wav_path = lib_dir / f"{cue_id}.wav"
        ext = el.extension_for_output_format(output_format)
        raw_stage = staging_dir / f"{cue_id}_{uuid.uuid4().hex[:8]}{ext}"
        last_exc: Exception | None = None
        gen_res: dict[str, Any] | None = None

        for attempt in range(3):
            try:
                gen_res = el.generate_sfx(
                    spec["prompt"],
                    out_path=raw_stage,
                    duration_seconds=spec.get("duration_seconds"),
                    prompt_influence=spec.get("prompt_influence"),
                    loop=bool(spec.get("loop", False)),
                    model_id=el.DEFAULT_SFX_MODEL,
                    output_format=output_format,
                    allow_format_fallback=True,
                    allowed_root=lib_dir,
                    timeout=180.0,
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                raw_stage.unlink(missing_ok=True)
                msg = str(exc).lower()
                if attempt < 2 and any(k in msg for k in ("429", "rate", "timeout", "502", "503", "504", "temporar")):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise

        if last_exc is not None or gen_res is None:
            raise RuntimeError(f"Failed generating editorial SFX {cue_id}: {last_exc}")

        try:
            convert_to_studio_wav(raw_stage, wav_path)
        finally:
            raw_stage.unlink(missing_ok=True)

        metrics = measure_acoustic_peak(wav_path)
        entry = {
            "cue_id": cue_id,
            "file": wav_path.name,
            "path": str(wav_path.resolve()),
            "category": spec["category"],
            "category_label": EDITORIAL_SFX_CATEGORIES.get(spec["category"], spec["category"]),
            "description": spec["description"],
            "use_for": list(spec.get("use_for") or []),
            "avoid_for": list(spec.get("avoid_for") or []),
            "tags": list(spec.get("tags") or []),
            "under_voiceover_db": spec.get("under_voiceover_db", -18.0),
            "source": "elevenlabs_generated",
            "provider": "ElevenLabs",
            "model_id": gen_res.get("model_id") or el.DEFAULT_SFX_MODEL,
            "raw_output_format": gen_res.get("output_format") or output_format,
            "prompt": spec["prompt"],
            "prompt_hash": _prompt_hash(spec),
            "duration_requested_sec": spec.get("duration_seconds"),
            "prompt_influence": spec.get("prompt_influence"),
            "loop": bool(spec.get("loop", False)),
            "align_default": spec.get("align_default", "peak"),
            "default_duck_db": spec.get("default_duck_db", -1.2),
            "bytes": wav_path.stat().st_size,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            **metrics,
        }
        return cue_id, entry

    if to_generate:
        workers = max(1, min(int(max_workers), len(to_generate)))
        if workers == 1:
            for idx, cid in enumerate(to_generate, 1):
                _, entry = _build_one(cid)
                assets_out[cid] = entry
                generated.append(cid)
                if progress_cb:
                    progress_cb({"cue_id": cid, "done": idx, "total": len(to_generate)})
        else:
            done_count = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_build_one, cid): cid for cid in to_generate}
                for fut in as_completed(futs):
                    cid, entry = fut.result()
                    assets_out[cid] = entry
                    generated.append(cid)
                    done_count += 1
                    if progress_cb:
                        progress_cb({"cue_id": cid, "done": done_count, "total": len(to_generate)})

    try:
        if staging_dir.is_dir() and not any(staging_dir.iterdir()):
            staging_dir.rmdir()
    except OSError:
        pass

    ordered_assets: dict[str, dict[str, Any]] = {}
    for cid in EDITORIAL_SFX_CATALOG:
        if cid in assets_out:
            ordered_assets[cid] = assets_out[cid]
    for cid, meta in assets_out.items():
        if cid not in ordered_assets:
            ordered_assets[cid] = meta

    manifest_doc: dict[str, Any] = {
        "schema_version": "1.0",
        "library_version": STUDIO_EDITORIAL_LIBRARY_VERSION,
        "provider": "ElevenLabs",
        "model_id": el.DEFAULT_SFX_MODEL,
        "format": {
            "sample_rate": STUDIO_SAMPLE_RATE,
            "channels": STUDIO_CHANNELS,
            "codec": "pcm_s24le",
            "bit_depth": STUDIO_BIT_DEPTH,
            "peak_headroom_dbfs": STUDIO_PEAK_HEADROOM_DBFS,
        },
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(ordered_assets),
        "categories": EDITORIAL_SFX_CATEGORIES,
        "text_animation_rules": TEXT_ANIMATION_SFX_RULES,
        "assets": ordered_assets,
    }

    manifest_path = lib_dir / "manifest.json"
    tmp_manifest = lib_dir / f".tmp_{uuid.uuid4().hex}_manifest.json"
    try:
        tmp_manifest.write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp_manifest.replace(manifest_path)
    finally:
        tmp_manifest.unlink(missing_ok=True)

    return {
        "ok": True,
        "library_dir": str(lib_dir.resolve()),
        "manifest_path": str(manifest_path.resolve()),
        "count": len(ordered_assets),
        "generated": generated,
        "cached": cached,
        "assets": ordered_assets,
    }


# ---------------------------------------------------------------------------
# Pro Multi-Layer Mixing & Mastering Engine
# ---------------------------------------------------------------------------


def _db_to_lin(db: float) -> float:
    return 10.0 ** (float(db) / 20.0)


def _resample_stereo_f32(
    samples: array.array,
    n_frames: int,
    pitch_ratio: float,
    sample_rate: int = STUDIO_SAMPLE_RATE,
) -> tuple[array.array, int]:
    """High-quality pitch-shift via resampling (`pitch_ratio > 1.0` = higher & slightly shorter).

    Uses Catmull-Rom cubic interpolation for organic micro-variations (`0.85..1.18`),
    and FFmpeg `asetrate+aresample` for wider pitch shifts.
    """
    r = float(pitch_ratio)
    if abs(r - 1.0) <= 1e-5 or n_frames < 4:
        return samples, n_frames

    if 0.85 <= r <= 1.18:
        out_frames = max(1, int(round(n_frames / r)))
        out = array.array("f", [0.0]) * (out_frames * 2)
        last_idx = n_frames - 1
        for i in range(out_frames):
            pos = i * r
            i1 = int(pos)
            t = pos - i1
            i0 = i1 - 1 if i1 > 0 else 0
            i2 = i1 + 1 if i1 < last_idx else last_idx
            i3 = i1 + 2 if i1 + 2 <= last_idx else last_idx

            t2 = t * t
            t3 = t2 * t
            w0 = -0.5 * t + t2 - 0.5 * t3
            w1 = 1.0 - 2.5 * t2 + 1.5 * t3
            w2 = 0.5 * t + 2.0 * t2 - 1.5 * t3
            w3 = -0.5 * t2 + 0.5 * t3

            b0 = i0 * 2
            b1 = i1 * 2
            b2 = i2 * 2
            b3 = i3 * 2
            out[i * 2] = (
                samples[b0] * w0
                + samples[b1] * w1
                + samples[b2] * w2
                + samples[b3] * w3
            )
            out[i * 2 + 1] = (
                samples[b0 + 1] * w0
                + samples[b1 + 1] * w1
                + samples[b2 + 1] * w2
                + samples[b3 + 1] * w3
            )
        return out, out_frames

    # Wider shift via FFmpeg polyphase resampler
    ffmpeg = _find_bin("ffmpeg", "SADEQ_FFMPEG")
    new_rate = max(8000, int(round(sample_rate * r)))
    cmd = [
        ffmpeg, "-nostdin", "-v", "error",
        "-f", "f32le", "-ar", str(sample_rate), "-ac", "2", "-i", "pipe:0",
        "-af", f"asetrate={new_rate},aresample={sample_rate}",
        "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1",
    ]
    proc = subprocess.run(cmd, input=samples.tobytes(), capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg pitch resample failed: {proc.stderr.decode('utf-8', errors='replace')[-400:]}")
    out = array.array("f")
    usable = (len(proc.stdout) // 8) * 8
    out.frombytes(proc.stdout[:usable])
    return out, len(out) // 2


def _pan_gains(pan: float) -> tuple[float, float, float, float]:
    """Balanced constant-power stereo panning matrix `(ll, lr, rl, rr)` for `pan in [-1, 1]`.

    At `pan = 0.0`, exact unity passthrough `(1, 0, 0, 1)`.
    When panned left (`p < 0`) or right (`p > 0`), smoothly steers stereo energy
    with subtle opposite-channel cross-blend so stereo Foley keeps full richness.
    """
    p = max(-1.0, min(1.0, float(pan)))
    angle = (p + 1.0) * (math.pi * 0.25)
    g_l = math.cos(angle) * math.sqrt(2.0)
    g_r = math.sin(angle) * math.sqrt(2.0)
    if p < 0.0:
        cross = -p * 0.28
        return g_l, cross * g_l * 0.5, 0.0, g_r
    if p > 0.0:
        cross = p * 0.28
        return g_l, 0.0, cross * g_r * 0.5, g_r
    return 1.0, 0.0, 0.0, 1.0


def _eval_pan_spec(pan_spec: Any, progress: float, time_sec: float) -> float:
    if pan_spec is None:
        return 0.0
    if isinstance(pan_spec, (int, float)):
        return max(-1.0, min(1.0, float(pan_spec)))
    if isinstance(pan_spec, (list, tuple)) and len(pan_spec) == 2:
        p0 = float(pan_spec[0])
        p1 = float(pan_spec[1])
        # Smooth cosine ease across active clip progress
        u = 0.5 * (1.0 - math.cos(math.pi * max(0.0, min(1.0, progress))))
        return max(-1.0, min(1.0, p0 + (p1 - p0) * u))
    if isinstance(pan_spec, dict):
        mode = str(pan_spec.get("mode", "static")).lower()
        if mode == "orbit":
            rate = float(pan_spec.get("rate_hz", 0.5))
            depth = max(0.0, min(1.0, float(pan_spec.get("depth", 0.75))))
            phase = float(pan_spec.get("phase", 0.0))
            return max(-1.0, min(1.0, depth * math.sin(math.tau * rate * time_sec + phase)))
        if mode == "sweep":
            p0 = float(pan_spec.get("start", -0.6))
            p1 = float(pan_spec.get("end", 0.6))
            u = 0.5 * (1.0 - math.cos(math.pi * max(0.0, min(1.0, progress))))
            return max(-1.0, min(1.0, p0 + (p1 - p0) * u))
        if "value" in pan_spec:
            return max(-1.0, min(1.0, float(pan_spec["value"])))
    return 0.0


def _expand_events(events: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expand multi-layer stack events & recipe presets into flat layer descriptors."""
    expanded: list[dict[str, Any]] = []
    for ev_idx, ev in enumerate(events or ()):
        if not isinstance(ev, dict):
            continue
        base_at = float(ev.get("at", 0.0))
        recipe_name = ev.get("recipe")
        layers = ev.get("layers")
        if recipe_name and not layers:
            if recipe_name not in CINEMA_STACK_RECIPES:
                raise ValueError(f"Unknown cinema stack recipe: {recipe_name!r}")
            layers = [dict(item) for item in CINEMA_STACK_RECIPES[recipe_name]]

        if isinstance(layers, (list, tuple)) and layers:
            parent_gain = float(ev.get("gain_db", 0.0))
            parent_duck = ev.get("duck_db")
            parent_duck_music = ev.get("duck_music")
            parent_pan = ev.get("pan")
            for l_idx, layer in enumerate(layers):
                if not isinstance(layer, dict):
                    continue
                merged = dict(layer)
                merged["at"] = float(layer.get("at", base_at))
                merged["offset_ms"] = float(ev.get("offset_ms", 0.0)) + float(layer.get("offset_ms", 0.0))
                merged["gain_db"] = parent_gain + float(layer.get("gain_db", 0.0))
                if "pan" not in merged and parent_pan is not None:
                    merged["pan"] = parent_pan
                if "duck_db" not in merged and parent_duck is not None:
                    merged["duck_db"] = parent_duck if l_idx == 0 else 0.0
                elif l_idx > 0 and "duck_db" not in merged:
                    merged["duck_db"] = 0.0
                if "duck_music" not in merged and parent_duck_music is not None:
                    merged["duck_music"] = parent_duck_music if l_idx == 0 else False
                merged["_event_index"] = ev_idx
                merged["_layer_index"] = l_idx
                expanded.append(merged)
        else:
            item = dict(ev)
            item["at"] = base_at
            item["_event_index"] = ev_idx
            item["_layer_index"] = 0
            expanded.append(item)
    return expanded


def _compute_sidechain_envelope_ms(
    duration_sec: float,
    triggers: Sequence[tuple[float, float]],
    *,
    attack_ms: float = 15.0,
    hold_ms: float = 45.0,
    release_ms: float = 280.0,
) -> list[float]:
    """Compute smooth 1 ms resolution linear gain envelope for automatic music sidechain ducking.

    Each trigger is `(hit_time_sec, duck_db)` where `duck_db < 0` (e.g. `-2.5`).
    """
    n_ms = max(1, int(math.ceil(duration_sec * 1000.0)) + 2)
    env_db = [0.0] * n_ms
    att = max(1.0, float(attack_ms))
    hold = max(0.0, float(hold_ms))
    rel = max(15.0, float(release_ms))
    rel_tail = int(math.ceil(rel * 4.5))

    for t_hit, duck_db in triggers:
        if duck_db >= -0.05:
            continue
        hit_ms = int(round(t_hit * 1000.0))
        att_start = max(0, int(math.floor(hit_ms - att)))
        hold_end = min(n_ms - 1, int(math.ceil(hit_ms + hold)))
        rel_end = min(n_ms - 1, hold_end + rel_tail)

        # Lookahead smooth cosine ramp down before transient peak
        for m in range(att_start, min(n_ms, hit_ms + 1)):
            u = (m - (hit_ms - att)) / att
            u = max(0.0, min(1.0, u))
            g_db = duck_db * (0.5 * (1.0 - math.cos(math.pi * u)))
            if g_db < env_db[m]:
                env_db[m] = g_db

        # Hold across impact body
        for m in range(max(0, hit_ms), hold_end + 1):
            if duck_db < env_db[m]:
                env_db[m] = duck_db

        # Smooth exponential release back to 0 dB
        for m in range(max(0, hold_end + 1), rel_end + 1):
            dt = float(m - hold_end)
            g_db = duck_db * math.exp(-dt / rel)
            if g_db < env_db[m]:
                env_db[m] = g_db

    return [10.0 ** (db / 20.0) for db in env_db]


def _mix_into_bus(
    bus: array.array,
    bus_frames: int,
    clip: array.array,
    clip_frames: int,
    start_frame: int,
    *,
    gain_lin: float = 1.0,
    pan_spec: Any = 0.0,
    fade_in_frames: int = 0,
    fade_out_frames: int = 0,
    clip_skip_frames: int = 0,
    sample_rate: int = STUDIO_SAMPLE_RATE,
) -> None:
    """Mix stereo `clip` into stereo `bus` with constant-power animated pan & click-free fades."""
    usable = clip_frames - clip_skip_frames
    if usable <= 0 or gain_lin <= 1e-8:
        return
    dst_start = max(0, start_frame)
    extra_skip = max(0, -start_frame)
    src_start = clip_skip_frames + extra_skip
    avail = min(clip_frames - src_start, bus_frames - dst_start)
    if avail <= 0:
        return

    fi = min(avail // 2, max(0, int(fade_in_frames)))
    fo = min(avail // 2, max(0, int(fade_out_frames)))
    is_dynamic_pan = isinstance(pan_spec, (list, tuple, dict))
    static_mat = _pan_gains(pan_spec if not is_dynamic_pan else 0.0)
    inv_denom = 1.0 / max(1, avail - 1)
    block = 64  # update dynamic pan every ~1.33 ms for buttery automation

    ll, lr, rl, rr = static_mat
    for i in range(avail):
        if is_dynamic_pan and (i % block == 0):
            prog = i * inv_denom
            t_sec = (dst_start + i) / float(sample_rate)
            p_val = _eval_pan_spec(pan_spec, prog, t_sec)
            ll, lr, rl, rr = _pan_gains(p_val)

        env = gain_lin
        if fi > 0 and i < fi:
            env *= 0.5 * (1.0 - math.cos(math.pi * i / fi))
        if fo > 0 and i >= avail - fo:
            rem = avail - 1 - i
            env *= 0.5 * (1.0 - math.cos(math.pi * rem / fo))

        s_idx = (src_start + i) * 2
        d_idx = (dst_start + i) * 2
        sl = clip[s_idx]
        sr_v = clip[s_idx + 1]
        bus[d_idx] += (sl * ll + sr_v * lr) * env
        bus[d_idx + 1] += (sl * rl + sr_v * rr) * env


def _build_master_filter_chain(
    *,
    sub_mono_hz: float,
    tape_saturation: float,
) -> str:
    """Build FFmpeg pre-loudnorm mastering chain: subsonic HPF + M/S <110Hz mono + warm tape clip."""
    parts: list[str] = []
    # 1. Subsonic cleanup + elliptical Mid/Side mono-centering below `sub_mono_hz`
    if sub_mono_hz and sub_mono_hz > 20.0:
        hz = float(sub_mono_hz)
        parts.append(
            f"highpass=f=22:poles=2,asplit=2[ms_m_in][ms_s_in];"
            f"[ms_m_in]pan=mono|c0=0.5*c0+0.5*c1[ms_mid];"
            f"[ms_s_in]pan=mono|c0=0.5*c0-0.5*c1,highpass=f={hz:.1f}:poles=2[ms_side];"
            f"[ms_mid][ms_side]amerge=inputs=2,pan=stereo|c0=c0+c1|c1=c0-c1"
        )
    else:
        parts.append("highpass=f=22:poles=2")

    # 2. Gentle warm analog tape soft-saturation (4x oversampled tanh, zero harsh digital clipping)
    sat = max(0.0, min(1.0, float(tape_saturation)))
    if sat > 1e-4:
        param = 1.0 + 0.8 * sat  # gentle 1.0..1.8 warm saturation curve
        thresh = max(0.65, 0.90 - 0.18 * sat)
        parts.append(f"asoftclip=type=tanh:threshold={thresh:.3f}:param={param:.3f}:output=0.98:oversample=4")

    return ",".join(parts)


def render_cinema_mix(
    out_path: os.PathLike | str,
    duration_sec: float,
    events: Sequence[dict[str, Any]],
    *,
    music_path: os.PathLike | str | None = None,
    music_tracks: Sequence[dict[str, Any]] | None = None,
    music_gain_db: float = -10.5,
    music_fade_in_sec: float = 0.35,
    music_fade_out_sec: float = 0.85,
    music_loop: bool = True,
    sfx_bus_gain_db: float = 0.0,
    sidechain_duck_db: float = -2.5,
    sidechain_attack_ms: float = 15.0,
    sidechain_hold_ms: float = 45.0,
    sidechain_release_ms: float = 280.0,
    sub_mono_hz: float = 110.0,
    tape_saturation: float = 0.18,
    target_lufs: float = -14.0,
    target_true_peak_dbtp: float = -1.5,
    target_lra: float = 9.0,
    auto_vary_repeats: bool = True,
    vary_window_sec: float = 1.6,
    data_dir: os.PathLike | str | None = None,
    sample_rate: int = STUDIO_SAMPLE_RATE,
    seed: int = 42,
    apply_loudnorm: bool = True,
) -> dict[str, Any]:
    """Render a cinema-grade 48 kHz 24-bit stereo mix with exact peak-transient alignment.

    Each item in `events` supports:
      - `at` (float seconds): target timeline timestamp for the acoustic peak (or onset/start).
      - `cue` (str): studio-v3 cue ID (or legacy canonical alias) OR `path` (str/Path) for custom stems.
      - `layers` (list[dict]) or `recipe` (str): multi-layer hit stacking!
      - `offset_ms` (float): fine micro-timing shift in milliseconds.
      - `align` ("peak" | "onset" | "start"): alignment anchor (default: cue's `align_default`, typically "peak").
      - `peak_offset_sec` (float): optional explicit peak offset override.
      - `gain_db` (float): gain trim in dB (default 0.0).
      - `velocity` (float): linear amplitude multiplier (default 1.0).
      - `pitch_ratio` / `pitch_pct` / `pitch_semitones`: pitch shift via resampling (peak offset auto-compensated!).
      - `pan`: float `-1..+1`, `(start, end)` sweep tuple, or `{"mode": "orbit", "rate_hz": ..., "depth": ..., "phase": ...}`.
      - `loop` (bool) & `duration_sec` / `max_duration_sec` (float): loop or trim ambient textures.
      - `fade_in_ms` / `fade_out_ms` (float): smooth cosine fades.
      - `duck_music` (bool) / `duck_db` (float): sidechain ducking on the music bed.
    """
    dur = float(duration_sec)
    if not math.isfinite(dur) or dur <= 0.05:
        raise ValueError("duration_sec must be a positive finite duration > 0.05s")
    sr = int(sample_rate)
    total_frames = max(1, int(round(dur * sr)))

    out_target = Path(out_path).expanduser().resolve()
    out_target.parent.mkdir(parents=True, exist_ok=True)
    resolved_data = resolve_data_dir(data_dir)
    rng = random.Random(int(seed))

    # Caches so repeated cues decode & inspect only once per mix
    decoded_cache: dict[str, tuple[array.array, int]] = {}
    peak_cache: dict[str, dict[str, Any]] = {}

    def _load_clip(path_str: str) -> tuple[array.array, int]:
        if path_str not in decoded_cache:
            decoded_cache[path_str] = _decode_to_stereo_f32(path_str, sample_rate=sr)
        return decoded_cache[path_str]

    def _get_peak_meta(path_str: str, studio_meta: dict[str, Any] | None) -> dict[str, Any]:
        if studio_meta and studio_meta.get("peak_offset_sec") is not None:
            return studio_meta
        if path_str not in peak_cache:
            peak_cache[path_str] = measure_acoustic_peak(path_str, sample_rate=sr)
        return peak_cache[path_str]

    # 1. Expand multi-layer stacks and resolve SFX layers
    layers = _expand_events(events)
    layers.sort(key=lambda item: (float(item.get("at", 0.0)) + float(item.get("offset_ms", 0.0)) / 1000.0, item.get("_event_index", 0), item.get("_layer_index", 0)))

    sfx_bus = array.array("f", [0.0]) * (total_frames * 2)
    last_seen_by_key: dict[str, tuple[float, int]] = {}
    sidechain_triggers: list[tuple[float, float]] = []
    events_placed: list[dict[str, Any]] = []
    sfx_bus_lin = _db_to_lin(sfx_bus_gain_db)

    for layer in layers:
        cue = layer.get("cue")
        raw_path = layer.get("path")
        studio_meta: dict[str, Any] | None = None

        if raw_path:
            wav_path = Path(raw_path).expanduser().resolve()
            if not wav_path.is_file():
                raise FileNotFoundError(f"SFX stem not found: {wav_path}")
            cue_key = str(wav_path)
        elif cue:
            studio_meta = resolve_sfx_cue(str(cue), resolved_data)
            if studio_meta is None:
                raise FileNotFoundError(
                    f"SFX cue {cue!r} not found in studio-v3 ({studio_sfx_dir(resolved_data)}) "
                    f"or wyzowl-sfx-kit ({wyzowl_sfx_dir(resolved_data)}). "
                    f"Run ensure_studio_sfx_pack() or choose_sfx_for_moment(), or pass an explicit path."
                )
            wav_path = Path(studio_meta["path"])
            cue_key = str(studio_meta.get("cue_id") or cue)
        else:
            continue

        clip_raw, clip_raw_frames = _load_clip(str(wav_path))
        peak_meta = _get_peak_meta(str(wav_path), studio_meta)
        raw_peak_sec = float(
            layer["peak_offset_sec"]
            if layer.get("peak_offset_sec") is not None
            else peak_meta.get("peak_offset_sec", 0.0)
        )
        raw_onset_sec = float(peak_meta.get("onset_offset_sec", 0.0))
        target_at = float(layer.get("at", 0.0)) + float(layer.get("offset_ms", 0.0)) / 1000.0

        # Organic micro-variation for consecutive hits of the same cue
        explicit_pitch = (
            layer.get("pitch_ratio") is not None
            or layer.get("pitch_pct") is not None
            or layer.get("pitch_semitones") is not None
        )
        pitch_ratio = 1.0
        auto_gain_jitter_db = 0.0

        if layer.get("pitch_ratio") is not None:
            pitch_ratio = float(layer["pitch_ratio"])
        elif layer.get("pitch_pct") is not None:
            pitch_ratio = 1.0 + float(layer["pitch_pct"]) / 100.0
        elif layer.get("pitch_semitones") is not None:
            pitch_ratio = 2.0 ** (float(layer["pitch_semitones"]) / 12.0)

        prev_t, repeat_count = last_seen_by_key.get(cue_key, (-1e9, 0))
        is_repeat = (target_at - prev_t) <= float(vary_window_sec)
        cur_repeat = (repeat_count + 1) if is_repeat else 0
        last_seen_by_key[cue_key] = (target_at, cur_repeat)

        if auto_vary_repeats and is_repeat and not explicit_pitch and not bool(layer.get("loop", False)):
            # Organic non-robotic pitch variation (±1.5%..+4.0%) + subtle velocity humanization
            mag = rng.uniform(0.015, 0.040)
            sign = 1.0 if (cur_repeat % 2 == 1) else -1.0
            # Keep pitch slightly tilted upward on tight cascades for tactile crispness
            if sign < 0.0:
                mag = rng.uniform(0.015, 0.025)
            pitch_ratio = 1.0 + sign * mag
            auto_gain_jitter_db = rng.uniform(-1.1, 0.7)

        pitch_ratio = max(0.5, min(2.0, pitch_ratio))
        clip_buf, clip_frames = _resample_stereo_f32(clip_raw, clip_raw_frames, pitch_ratio, sample_rate=sr)
        eff_peak_sec = raw_peak_sec / pitch_ratio
        eff_onset_sec = raw_onset_sec / pitch_ratio

        # Optional looping / trimming for ambient textures
        is_loop = bool(layer.get("loop", studio_meta.get("loop", False) if studio_meta else False))
        max_dur = layer.get("duration_sec", layer.get("max_duration_sec"))
        if is_loop and max_dur is not None:
            want_frames = max(1, int(round(float(max_dur) * sr)))
            if want_frames > clip_frames and clip_frames > 0:
                xfade = min(clip_frames // 8, int(sr * 0.08))
                step = max(1, clip_frames - xfade)
                looped = array.array("f", [0.0]) * (want_frames * 2)
                pos = 0
                while pos < want_frames:
                    seg_len = min(clip_frames, want_frames - pos)
                    for i in range(seg_len):
                        w = 1.0
                        if pos > 0 and xfade > 0 and i < xfade:
                            w = 0.5 * (1.0 - math.cos(math.pi * i / xfade))
                        elif pos + step < want_frames and xfade > 0 and i >= clip_frames - xfade:
                            rem = clip_frames - 1 - i
                            w = 0.5 * (1.0 - math.cos(math.pi * rem / xfade))
                        looped[(pos + i) * 2] += clip_buf[i * 2] * w
                        looped[(pos + i) * 2 + 1] += clip_buf[i * 2 + 1] * w
                    pos += step
                clip_buf, clip_frames = looped, want_frames
            elif want_frames < clip_frames:
                clip_buf = clip_buf[: want_frames * 2]
                clip_frames = want_frames
        elif max_dur is not None:
            want_frames = max(1, int(round(float(max_dur) * sr)))
            if want_frames < clip_frames:
                clip_buf = clip_buf[: want_frames * 2]
                clip_frames = want_frames

        # Peak / onset / start alignment
        default_align = "start" if is_loop else str((studio_meta or {}).get("align_default", "peak"))
        align_mode = str(layer.get("align", default_align)).strip().lower()
        if align_mode == "peak":
            anchor_sec = eff_peak_sec
        elif align_mode == "onset":
            anchor_sec = eff_onset_sec
        else:
            anchor_sec = 0.0

        start_frame = int(round((target_at - anchor_sec) * sr))
        trim_in_frames = max(0, -start_frame)
        fade_in_ms = float(layer.get("fade_in_ms", 4.0 if trim_in_frames > 0 else 0.0))
        fade_out_ms = float(layer.get("fade_out_ms", 20.0 if (max_dur is not None or start_frame + clip_frames > total_frames) else 2.0))
        fade_in_frames = int(round(fade_in_ms * sr / 1000.0))
        fade_out_frames = int(round(fade_out_ms * sr / 1000.0))

        base_gain_db = layer.get("gain_db")
        if base_gain_db is None and bool(layer.get("under_voiceover")) and studio_meta and studio_meta.get("under_voiceover_db") is not None:
            base_gain_db = float(studio_meta["under_voiceover_db"])
        gain_db = float(base_gain_db if base_gain_db is not None else 0.0) + auto_gain_jitter_db
        velocity = max(0.0, float(layer.get("velocity", 1.0)))
        gain_lin = _db_to_lin(gain_db) * velocity * sfx_bus_lin
        pan_spec = layer.get("pan_sweep", layer.get("pan", 0.0))

        _mix_into_bus(
            sfx_bus,
            total_frames,
            clip_buf,
            clip_frames,
            start_frame,
            gain_lin=gain_lin,
            pan_spec=pan_spec,
            fade_in_frames=fade_in_frames,
            fade_out_frames=fade_out_frames,
            sample_rate=sr,
        )

        # Register sidechain ducking trigger on hero transients
        default_duck = (
            0.0
            if (is_loop or align_mode == "start")
            else float((studio_meta or {}).get("default_duck_db", sidechain_duck_db))
        )
        # Honor caller's global sidechain_duck_db scaling unless event explicitly specifies duck_db
        if layer.get("duck_db") is not None:
            ev_duck_db = float(layer["duck_db"])
        elif layer.get("duck_music") is False:
            ev_duck_db = 0.0
        elif default_duck < 0.0 and sidechain_duck_db < 0.0:
            ev_duck_db = max(default_duck, float(sidechain_duck_db) * (default_duck / -2.5))
            ev_duck_db = max(-6.0, min(0.0, ev_duck_db))
        else:
            ev_duck_db = float(sidechain_duck_db) if (not is_loop and layer.get("duck_music", True)) else 0.0

        if ev_duck_db < -0.05 and 0.0 <= target_at <= dur:
            sidechain_triggers.append((target_at, ev_duck_db))

        placed_start_sec = start_frame / float(sr)
        events_placed.append({
            "cue": cue or wav_path.stem,
            "path": str(wav_path),
            "target_at_sec": round(target_at, 6),
            "align": align_mode,
            "raw_peak_offset_sec": round(raw_peak_sec, 6),
            "effective_peak_offset_sec": round(eff_peak_sec, 6),
            "placed_start_sec": round(placed_start_sec, 6),
            "expected_peak_at_sec": round(placed_start_sec + eff_peak_sec, 6),
            "pitch_ratio": round(pitch_ratio, 5),
            "gain_db": round(gain_db, 2),
            "pan": pan_spec if not isinstance(pan_spec, tuple) else list(pan_spec),
            "duck_db": round(ev_duck_db, 2),
        })

    # 2. Build music bus (optional single `music_path` and/or list `music_tracks`) + sidechain ducking
    all_music_specs: list[dict[str, Any]] = []
    if music_path:
        all_music_specs.append({
            "path": str(music_path),
            "at": 0.0,
            "gain_db": music_gain_db,
            "fade_in_sec": music_fade_in_sec,
            "fade_out_sec": music_fade_out_sec,
            "loop": music_loop,
            "pan": 0.0,
        })
    for mt in (music_tracks or ()):
        if isinstance(mt, dict) and mt.get("path"):
            spec_m = dict(mt)
            spec_m.setdefault("at", 0.0)
            spec_m.setdefault("gain_db", music_gain_db)
            spec_m.setdefault("fade_in_sec", music_fade_in_sec)
            spec_m.setdefault("fade_out_sec", music_fade_out_sec)
            spec_m.setdefault("loop", music_loop)
            all_music_specs.append(spec_m)

    music_bus: array.array | None = None
    if all_music_specs:
        music_bus = array.array("f", [0.0]) * (total_frames * 2)
        for m_spec in all_music_specs:
            m_path = Path(m_spec["path"]).expanduser().resolve()
            if not m_path.is_file():
                raise FileNotFoundError(f"Music track not found: {m_path}")
            m_buf, m_frames = _load_clip(str(m_path))
            if m_frames <= 0:
                continue
            m_start = max(0, int(round(float(m_spec.get("at", 0.0)) * sr)))
            m_dur_sec = m_spec.get("duration_sec")
            want_frames = (
                min(total_frames - m_start, int(round(float(m_dur_sec) * sr)))
                if m_dur_sec is not None
                else (total_frames - m_start)
            )
            if want_frames <= 0:
                continue
            if bool(m_spec.get("loop", True)) and m_frames < want_frames:
                xf = min(m_frames // 8, int(sr * 0.15))
                step = max(1, m_frames - xf)
                tiled = array.array("f", [0.0]) * (want_frames * 2)
                pos = 0
                while pos < want_frames:
                    seg = min(m_frames, want_frames - pos)
                    for i in range(seg):
                        w = 1.0
                        if pos > 0 and xf > 0 and i < xf:
                            w = 0.5 * (1.0 - math.cos(math.pi * i / xf))
                        elif pos + step < want_frames and xf > 0 and i >= m_frames - xf:
                            rem = m_frames - 1 - i
                            w = 0.5 * (1.0 - math.cos(math.pi * rem / xf))
                        tiled[(pos + i) * 2] += m_buf[i * 2] * w
                        tiled[(pos + i) * 2 + 1] += m_buf[i * 2 + 1] * w
                    pos += step
                m_buf, m_frames = tiled, want_frames
            else:
                if m_frames > want_frames:
                    m_buf = m_buf[: want_frames * 2]
                    m_frames = want_frames

            fi_frames = int(round(max(0.0, float(m_spec.get("fade_in_sec", 0.35))) * sr))
            fo_frames = int(round(max(0.0, float(m_spec.get("fade_out_sec", 0.85))) * sr))
            _mix_into_bus(
                music_bus,
                total_frames,
                m_buf,
                m_frames,
                m_start,
                gain_lin=_db_to_lin(float(m_spec.get("gain_db", music_gain_db))),
                pan_spec=m_spec.get("pan", 0.0),
                fade_in_frames=fi_frames,
                fade_out_frames=fo_frames,
                sample_rate=sr,
            )

        # Apply smooth automatic sidechain ducking around hero SFX transients
        if sidechain_triggers and sidechain_duck_db < -0.05:
            env_ms = _compute_sidechain_envelope_ms(
                dur,
                sidechain_triggers,
                attack_ms=sidechain_attack_ms,
                hold_ms=sidechain_hold_ms,
                release_ms=sidechain_release_ms,
            )
            frames_per_ms = sr / 1000.0
            max_ms_idx = len(env_ms) - 1
            for f in range(total_frames):
                ms_pos = f / frames_per_ms
                m0 = int(ms_pos)
                frac = ms_pos - m0
                if m0 >= max_ms_idx:
                    g = env_ms[max_ms_idx]
                else:
                    g = env_ms[m0] + (env_ms[m0 + 1] - env_ms[m0]) * frac
                music_bus[f * 2] *= g
                music_bus[f * 2 + 1] *= g

    # 3. Sum buses + protect pre-master headroom so float->master never hard-clips
    master_bus = sfx_bus
    if music_bus is not None:
        for i in range(total_frames * 2):
            master_bus[i] += music_bus[i]

    # Gentle boundary safety fade (2 ms) to guarantee zero clicks
    edge_f = min(total_frames // 8, int(sr * 0.002))
    for i in range(edge_f):
        g = 0.5 * (1.0 - math.cos(math.pi * i / max(1, edge_f)))
        master_bus[i * 2] *= g
        master_bus[i * 2 + 1] *= g
        j = total_frames - 1 - i
        master_bus[j * 2] *= g
        master_bus[j * 2 + 1] *= g

    pre_peak = max((abs(x) for x in master_bus), default=0.0)
    if pre_peak > 0.92:
        scale = 0.92 / pre_peak
        for i in range(total_frames * 2):
            master_bus[i] *= scale

    # 4. Run FFmpeg mastering chain: M/S <110Hz mono + warm tape soft-clip + 2-pass loudnorm
    ffmpeg = _find_bin("ffmpeg", "SADEQ_FFMPEG")
    pre_chain = _build_master_filter_chain(sub_mono_hz=sub_mono_hz, tape_saturation=tape_saturation)

    with tempfile.TemporaryDirectory(prefix="sadeq-mix-", dir=str(out_target.parent)) as tmp_dir:
        tmp_dir_p = Path(tmp_dir)
        pre_master_wav = tmp_dir_p / "pre_master.wav"
        # Stage 4a: render pre-master (M/S sub-mono + warm tape soft-saturation)
        pre_cmd = [
            ffmpeg, "-nostdin", "-v", "error", "-y",
            "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
            "-filter_complex", f"[0:a]{pre_chain}[out]",
            "-map", "[out]",
            "-ar", str(sr), "-ac", "2", "-c:a", "pcm_f32le",
            str(pre_master_wav),
        ]
        res_pre = subprocess.run(pre_cmd, input=master_bus.tobytes(), capture_output=True, timeout=180)
        if res_pre.returncode != 0 or not pre_master_wav.is_file():
            err = res_pre.stderr.decode("utf-8", errors="replace")[-600:]
            raise RuntimeError(f"FFmpeg pre-master chain failed: {err}")

        # Stage 4b: two-pass linear loudnorm to target_lufs / target_true_peak_dbtp -> 24-bit WAV
        final_tmp = out_target.parent / f".tmp_{uuid.uuid4().hex}_{out_target.name}"
        try:
            loudnorm_filter = None
            if apply_loudnorm and pre_peak > 1e-5:
                p1_cmd = [
                    ffmpeg, "-nostdin", "-hide_banner",
                    "-i", str(pre_master_wav),
                    "-af", (
                        f"loudnorm=I={float(target_lufs):.2f}:"
                        f"TP={float(target_true_peak_dbtp):.2f}:"
                        f"LRA={float(target_lra):.2f}:print_format=json"
                    ),
                    "-f", "null", "-",
                ]
                p1 = subprocess.run(p1_cmd, capture_output=True, text=True, timeout=120)
                m_json = _LOUDNORM_JSON_RE.search(p1.stderr or "")
                if m_json:
                    try:
                        stats = json.loads(m_json.group(0))
                        in_i = float(stats["input_i"])
                        in_tp = float(stats["input_tp"])
                        in_lra = float(stats["input_lra"])
                        in_thr = float(stats["input_thresh"])
                        off = float(stats["target_offset"])
                        if all(math.isfinite(v) for v in (in_i, in_tp, in_lra, in_thr, off)) and in_i > -65.0:
                            loudnorm_filter = (
                                f"loudnorm=I={float(target_lufs):.2f}:"
                                f"TP={float(target_true_peak_dbtp):.2f}:"
                                f"LRA={float(target_lra):.2f}:"
                                f"measured_I={in_i:.2f}:measured_TP={in_tp:.2f}:"
                                f"measured_LRA={in_lra:.2f}:measured_thresh={in_thr:.2f}:"
                                f"offset={off:.2f}:linear=true"
                            )
                    except (KeyError, ValueError, TypeError):
                        loudnorm_filter = None

            tp_limit_lin = max(0.1, min(0.99, _db_to_lin(float(target_true_peak_dbtp))))
            lim = f"alimiter=limit={tp_limit_lin:.4f}:attack=2:release=40:level=false:latency=true"
            if loudnorm_filter:
                post_af = f"{loudnorm_filter},{lim}"
            elif apply_loudnorm and pre_peak > 1e-5:
                post_af = (
                    f"loudnorm=I={float(target_lufs):.2f}:"
                    f"TP={float(target_true_peak_dbtp):.2f}:"
                    f"LRA={float(target_lra):.2f},"
                    f"{lim}"
                )
            else:
                post_af = lim

            p2_cmd = [
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-i", str(pre_master_wav),
                "-af", post_af,
                "-t", f"{dur:.6f}",
                "-ar", str(sr), "-ac", "2",
                "-c:a", "pcm_s24le",
                str(final_tmp),
            ]
            res_p2 = subprocess.run(p2_cmd, capture_output=True, text=True, timeout=180)
            if res_p2.returncode != 0 or not final_tmp.is_file() or final_tmp.stat().st_size < 44:
                err = (res_p2.stderr or "")[-600:]
                raise RuntimeError(f"FFmpeg mastering pass failed: {err}")
            final_tmp.replace(out_target)
        finally:
            final_tmp.unlink(missing_ok=True)

    loud = measure_loudness(out_target)
    return {
        "ok": True,
        "out_path": str(out_target),
        "duration_sec": round(dur, 6),
        "sample_rate": sr,
        "channels": STUDIO_CHANNELS,
        "bit_depth": STUDIO_BIT_DEPTH,
        "codec": "pcm_s24le",
        "bytes": out_target.stat().st_size,
        "integrated_lufs": loud.get("integrated_lufs"),
        "true_peak_dbtp": loud.get("true_peak_dbtp"),
        "lra_lu": loud.get("lra_lu"),
        "target_lufs": float(target_lufs),
        "target_true_peak_dbtp": float(target_true_peak_dbtp),
        "sub_mono_hz": float(sub_mono_hz),
        "tape_saturation": float(tape_saturation),
        "sidechain_duck_db": float(sidechain_duck_db),
        "sidechain_trigger_count": len(sidechain_triggers),
        "has_music": bool(all_music_specs),
        "events_count": len(events_placed),
        "events_placed": events_placed,
    }
