"""12 Original Arabic + English Sadeq Studio Style Packs + Custom Pack Persistence.

Design principles (AGENTS.md & Phase 2/3/4 Verification):
- 100% original Sadeq Studio creative DNA — zero copied third-party templates,
  private client projects/names, or trademarked OS/design-tool motifs.
- Dynamic local font chains resolved through typography.py so Sadeq's actual
  installed fonts are used immediately with safe fallback chains.
- Strict project-memory brand color precedence (zero cross-brand palette bleed).
- Chest caption safe zone locked to y = 56..70% and x < 85%.
- Arabic typography craft: optical scaling 1.10x, line-height 1.42,
  whole-word-only motion, isolation: isolate, BiDi <bdi dir="ltr"> isolation,
  and tabular numerals on KPI counters.
- Anti-fatigue pacing guardrails: card cooldowns, breathing valleys,
  silence clamping 180..240ms, and restrained SFX (-18..-24 dBFS).
- Custom user Style Packs persist strictly inside `<data_dir>/style-packs/<pack_id>.json`
  with atomic writes and enforced RTL/safe-zone guardrails.
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable

import typography

STYLE_PACK_IDS = (
    'studio-wall-depth',
    'editorial-spotlight',
    'podcast-rhythm',
    'glass-clarity',
    'lounge-prestige',
    'tactile-story',
    'hairline-editorial',
    'documentary-depth',
    'device-showcase',
    'realestate-speedramp',
    'walktalk-gold-depth',
    'luxury-serif-authority',
)

BUILTIN_STYLE_PACK_IDS = STYLE_PACK_IDS

LEGACY_STYLE_PACK_ALIASES: dict[str, str] = {
    'custom-realestate-speedramp': 'realestate-speedramp',
    'custom-walktalk-gold-depth': 'walktalk-gold-depth',
    'custom-luxury-serif-authority': 'luxury-serif-authority',
}

_HEX_RE = re.compile(r'#[0-9a-fA-F]{6}\b')
_SAFE_PACK_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')

_VALID_CAPTION_THEMES = (
    'chest_whisper',
    'one_loud_word',
    'soft_glow',
    'frosted_pill',
    'two_tone_stack',
)
_VALID_SPRING_PRESETS = ('editorial_settle', 'snappy_card', 'kinetic_pop', 'none')
_VALID_CAMERA_MODES = ('static', 'punchIn', 'pushIn', 'pullOut', 'handheld')
_VALID_TRANSITION_TYPES = (
    'cut',
    'dissolve',
    'whipLeft',
    'whipRight',
    'lightLeak',
    'rackFocus',
    'halftone',
    'matte',
)
_VALID_COLOR_PRESETS = (
    'natural',
    'warm_editorial',
    'clean_commercial',
    'crisp_tech',
    'moody_lounge',
    'selective_mono',
    'tactile_warm',
    'podcast_amber',
)
_VALID_SHADOW_MODES = ('soft_ambient', 'physical_paper', 'none')
_DEFAULT_FONT_CHAINS = {
    'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
    'caption': ['Alexandria', 'Noto Sans Arabic', 'Almarai', 'Hacen Beirut'],
    'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
    'latin': ['Montserrat', 'Poppins', 'Alexandria'],
}

# Neutral fallback palette used ONLY when a project has no saved brand colors yet.
# Intentionally monochrome/neutral stone so no client's brand bleeds into another.
_NEUTRAL_PALETTE = {
    'brand_primary': '#F4F2ED',
    'primary_accent': '#D6D1C7',
    'ink': '#F5F3EE',
    'ink_muted': 'rgba(245,243,238,0.72)',
    'surface': 'rgba(18,18,20,0.62)',
    'surface_border': 'rgba(255,255,255,0.16)',
    'paper_surface': '#F4F0E8',
    'paper_ink': '#191817',
    'accent_source': 'neutral_fallback',
}

_BASE_ARABIC_TYPOGRAPHY = {
    'arabic_optical_scale': 1.10,
    'line_height': 1.42,
    'whole_word_only': True,
    'isolation': True,
    'bidi_isolation': True,
    'tabular_nums': True,
}

_PACK_DEFINITIONS: dict[str, dict[str, Any]] = {
    'studio-wall-depth': {
        'id': 'studio-wall-depth',
        'version': '1.0',
        'name_ar': 'عمق الجدار',
        'name_en': 'Studio Wall Depth',
        'summary_ar': 'عنوان هندسي عريض خلف المتحدث مع كابشن هادئ بالصدر وحركة كاميرا ناعمة.',
        'summary_en': 'Bold geometric display typography masked behind the speaker with quiet chest captions and subtle 3% drift.',
        'best_for': ['founder_intro', 'talking_head_hook', 'personal_brand', 'hiring_reel'],
        'signature_macros': ['depth_hook_title', 'camera_punch_in', 'calloutFrame'],
        'font_chains': {
            'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Alexandria', 'Noto Sans Arabic', 'Almarai', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 900,
            'caption_weight': 400,
            'emphasis_weight': 800,
            'display_size': 124,
            'caption_size': 56,
        },
        'captions': {
            'theme': 'one_loud_word',
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'rgba(18,18,20,0.52)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'clean_translucent',
            'tint': 'rgba(18,18,20,0.60)',
            'border_hairline': 'rgba(255,255,255,0.16)',
            'border_radius': 18,
            'glass_blur_px': 16,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 240,
            'exit_ms': 130,
            'directional_blur': False,
            'default_camera': {'mode': 'handheld', 'scale': 1.03, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.35, 'driftHz': 0.28},
            'default_transition': {'type': 'rackFocus', 'duration': 0.28},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.0,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.5,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 240],
            'default_jcut_ms': 200,
            'default_punch_in_scale': 1.12,
        },
        'color_grade': {
            'preset': 'natural',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.14,
            'halationOpacity': 0.12,
            'vignetteStrength': 0.18,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'sfx_headroom_db': -20.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
    },

    'editorial-spotlight': {
        'id': 'editorial-spotlight',
        'version': '1.0',
        'name_ar': 'تغطية تحريرية',
        'name_en': 'Editorial Spotlight',
        'summary_ar': 'أسلوب تحريري راقي بإطار تركيز رفيع وتباين وزني واضح وومضة ضوء دافئة.',
        'summary_en': 'Refined editorial restraint with clean hairline focus frames, light/heavy weight contrast, and warm optical flashes.',
        'best_for': ['brand_story', 'documentary_hook', 'architecture_promo', 'luxury_editorial'],
        'signature_macros': ['editorial_callout', 'depth_hook_title', 'paper_quote'],
        'font_chains': {
            'display': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 800,
            'caption_weight': 300,
            'emphasis_weight': 800,
            'display_size': 108,
            'caption_size': 52,
            'accent_period': True,
        },
        'captions': {
            'theme': 'chest_whisper',
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0,
            'accent_bg': 'transparent',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'hairline_editorial',
            'tint': 'rgba(18,17,16,0.58)',
            'border_hairline': 'rgba(255,255,255,0.22)',
            'border_radius': 10,
            'callout_frame_style': 'corner_ticks',
            'glass_blur_px': 12,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 260,
            'exit_ms': 140,
            'directional_blur': False,
            'default_camera': {'mode': 'pushIn', 'scale': 1.05, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.20, 'driftHz': 0.25},
            'default_transition': {'type': 'lightLeak', 'duration': 0.32, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [190, 240],
            'default_jcut_ms': 220,
            'default_punch_in_scale': 1.10,
        },
        'color_grade': {
            'preset': 'warm_editorial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.16,
            'halationOpacity': 0.18,
            'vignetteStrength': 0.22,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.35,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'sfx_headroom_db': -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -16.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
    },

    'podcast-rhythm': {
        'id': 'podcast-rhythm',
        'version': '1.0',
        'name_ar': 'إيقاع البودكاست',
        'name_en': 'Podcast Rhythm',
        'summary_ar': 'هوك رقمي بالخلفية وتناوب لقطات ناعم مع شريط تعريف يميني وكابشن سطرين.',
        'summary_en': 'Depth stat hooks, eye-line punch-in alternation, RTL lower-third credentials, and two-tone chest captions with J-cut audio bridges.',
        'best_for': ['podcast_clip', 'interview_excerpt', 'expert_commentary', 'educational_iraqi'],
        'signature_macros': ['depth_hook_title', 'camera_punch_in', 'lower_third', 'paper_quote'],
        'font_chains': {
            'display': ['Alexandria', 'Cairo', 'Noto Kufi Arabic', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Almarai', 'Cairo', 'Hacen Beirut'],
            'emphasis': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 800,
            'caption_weight': 500,
            'emphasis_weight': 800,
            'display_size': 120,
            'caption_size': 54,
        },
        'captions': {
            'theme': 'two_tone_stack',
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'rgba(20,18,16,0.54)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'warm_card_and_pill',
            'tint': 'rgba(20,18,16,0.68)',
            'border_hairline': 'rgba(255,255,255,0.14)',
            'border_radius': 16,
            'glass_blur_px': 14,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
        },
        'motion': {
            'spring_preset': 'snappy_card',
            'enter_ms': 220,
            'exit_ms': 120,
            'directional_blur': False,
            'default_camera': {'mode': 'static', 'scale': 1.0, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.0, 'driftHz': 0.30},
            'default_transition': {'type': 'cut', 'duration': 0.0},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.0,
            'breathing_valley_interval_sec': 14.0,
            'breathing_valley_min_sec': 2.5,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 230],
            'default_jcut_ms': 220,
            'default_punch_in_scale': 1.12,
        },
        'color_grade': {
            'preset': 'podcast_amber',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.12,
            'halationOpacity': 0.10,
            'vignetteStrength': 0.16,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.25,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'sfx_headroom_db': -22.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -17.0,
            'music_duck_db': -18.0,
            'target_lufs': -14.0,
        },
    },

    'glass-clarity': {
        'id': 'glass-clarity',
        'version': '1.0',
        'name_ar': 'بطاقات زجاجية',
        'name_en': 'Glass Clarity',
        'summary_ar': 'بطاقات زجاجية ضبابية للأرقام وقوائم التحقق مع وضع PiP وانتقالات سريعة نظيفة.',
        'summary_en': 'True frosted-glass KPI counters, RTL checklists, stacking tags, and full-to-PiP layout shifts with directional shutter blur.',
        'best_for': ['service_ad', 'saas_explainer', 'clinic_business_ad', 'educational_framework'],
        'signature_macros': ['glass_stat_card', 'rtl_checklist', 'stack_tags', 'pip_mode'],
        'font_chains': {
            'display': ['29LT Bukra', 'DIN Next LT Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Almarai', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['29LT Bukra', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 700,
            'caption_weight': 400,
            'emphasis_weight': 700,
            'display_size': 96,
            'caption_size': 54,
        },
        'captions': {
            'theme': 'frosted_pill',
            'max_words_per_chunk': 3,
            'safe_y_pct': 62.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 78.0,
            'accent_bg': 'rgba(18,20,24,0.58)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'frosted_glass',
            'tint': 'rgba(18,20,24,0.56)',
            'border_hairline': 'rgba(255,255,255,0.20)',
            'border_radius': 20,
            'glass_blur_px': 20,
            'shadow': 'soft_ambient',
            'depth_behind_subject': False,
        },
        'motion': {
            'spring_preset': 'snappy_card',
            'enter_ms': 220,
            'exit_ms': 120,
            'directional_blur': True,
            'default_camera': {'mode': 'static', 'scale': 1.0, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.15, 'driftHz': 0.30},
            'default_transition': {'type': 'whipRight', 'duration': 0.22, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 2.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.2,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 220],
            'default_jcut_ms': 180,
            'default_punch_in_scale': 1.10,
        },
        'color_grade': {
            'preset': 'clean_commercial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.10,
            'halationOpacity': 0.08,
            'vignetteStrength': 0.14,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.20,
        },
        'audio_mix': {
            'sfx_kit': 'clean_tactile',
            'sfx_headroom_db': -20.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
    },

    'lounge-prestige': {
        'id': 'lounge-prestige',
        'version': '1.0',
        'name_ar': 'فخامة داكنة',
        'name_en': 'Lounge Prestige',
        'summary_ar': 'قوس زجاجي شفاف خلف المتحدث مع إضاءة دافئة وتباين خطي فاخر وتحبيب سينمائي.',
        'summary_en': 'Dark cohesive studio atmosphere with a tall behind-subject translucent arch, restrained high-contrast type, and film grain + halation.',
        'best_for': ['luxury_offer', 'high_ticket_b2b', 'hospitality_perfume', 'authority_positioning'],
        'signature_macros': ['glass_arch', 'glass_stat_card', 'depth_hook_title'],
        'font_chains': {
            'display': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 800,
            'caption_weight': 300,
            'emphasis_weight': 700,
            'display_size': 112,
            'caption_size': 52,
            'accent_period': True,
        },
        'captions': {
            'theme': 'soft_glow',
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0,
            'accent_bg': 'rgba(14,13,16,0.52)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'lounge_glass_arch',
            'tint': 'rgba(14,13,16,0.56)',
            'border_hairline': 'rgba(255,255,255,0.22)',
            'border_radius': 24,
            'glass_blur_px': 22,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 280,
            'exit_ms': 150,
            'directional_blur': False,
            'default_camera': {'mode': 'pushIn', 'scale': 1.04, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.25, 'driftHz': 0.22},
            'default_transition': {'type': 'dissolve', 'duration': 0.35},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [200, 240],
            'default_jcut_ms': 220,
            'default_punch_in_scale': 1.09,
        },
        'color_grade': {
            'preset': 'moody_lounge',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.18,
            'halationOpacity': 0.24,
            'vignetteStrength': 0.30,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.40,
        },
        'audio_mix': {
            'sfx_kit': 'lounge_subtle',
            'sfx_headroom_db': -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -14.0,
            'music_duck_db': -15.0,
            'target_lufs': -14.0,
        },
    },

    'tactile-story': {
        'id': 'tactile-story',
        'version': '1.0',
        'name_ar': 'قصة ورقية',
        'name_en': 'Tactile Story',
        'summary_ar': 'بطاقات ورقية بظلال واقعية وحركة ضبابية اتجاهية مع إبراز كلمة مفتاحية واحدة.',
        'summary_en': 'Warm tactile paper cards with physical drop shadows, directional shutter motion blur, and single-keyword visual focus.',
        'best_for': ['voiceover_explainer', 'product_story', 'faceless_reel', 'photo_essay'],
        'signature_macros': ['paper_quote', 'editorial_callout', 'stack_tags', 'rtl_checklist'],
        'font_chains': {
            'display': ['Rakkas', 'Hacen Beirut', 'Cairo', 'Alexandria'],
            'caption': ['Almarai', 'Cairo', 'Noto Sans Arabic', 'Hacen Beirut'],
            'emphasis': ['Cairo', 'Alexandria', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Poppins', 'Montserrat'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 700,
            'caption_weight': 400,
            'emphasis_weight': 800,
            'display_size': 104,
            'caption_size': 54,
        },
        'captions': {
            'theme': 'one_loud_word',
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'rgba(26,23,20,0.58)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'tactile_paper',
            'tint': 'rgba(26,23,20,0.62)',
            'border_hairline': 'rgba(25,24,23,0.14)',
            'border_radius': 14,
            'callout_frame_style': 'dashed_editorial',
            'glass_blur_px': 10,
            'shadow': 'physical_paper',
            'depth_behind_subject': False,
        },
        'motion': {
            'spring_preset': 'snappy_card',
            'enter_ms': 230,
            'exit_ms': 125,
            'directional_blur': True,
            'default_camera': {'mode': 'handheld', 'scale': 1.03, 'anchorX': 50.0, 'anchorY': 45.0, 'driftAmp': 0.35, 'driftHz': 0.32},
            'default_transition': {'type': 'whipRight', 'duration': 0.24, 'sfx': 'paper_flick'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 2.8,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.2,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 230],
            'default_jcut_ms': 200,
            'default_punch_in_scale': 1.11,
        },
        'color_grade': {
            'preset': 'tactile_warm',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.20,
            'halationOpacity': 0.14,
            'vignetteStrength': 0.20,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'tactile_paper',
            'sfx_headroom_db': -19.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
    },

    'hairline-editorial': {
        'id': 'hairline-editorial',
        'version': '1.0',
        'name_ar': 'خط شعرة تحريري',
        'name_en': 'Hairline Editorial',
        'summary_ar': 'إطار هندسي رفيع بسمك بكسل واحد مع كابشن هامس بالصدر وإبراز كلمة واحدة وتوقيت تحريري متزن.',
        'summary_en': 'Ultra-clean 1px geometric hairline frames, quiet whisper chest captions with a single bold emphasis word, restrained editorial settle timing, and subtle warm film grain.',
        'best_for': ['editorial_essay', 'founder_thought_leadership', 'design_studio', 'minimal_brand_story'],
        'signature_macros': ['hairline_frame', 'editorial_callout', 'paper_quote', 'depth_hook_title'],
        'font_chains': {
            'display': ['Alexandria', 'Cairo', 'Noto Kufi Arabic', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Cairo', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 700,
            'caption_weight': 300,
            'emphasis_weight': 800,
            'display_size': 102,
            'caption_size': 50,
            'accent_period': True,
        },
        'captions': {
            'theme': 'chest_whisper',
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0,
            'accent_bg': 'transparent',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'hairline_geometric',
            'tint': 'rgba(20,19,18,0.46)',
            'border_hairline': 'rgba(245,243,238,0.34)',
            'border_width': 1.0,
            'border_radius': 6,
            'callout_frame_style': 'hairline',
            'corner_ticks': True,
            'glass_blur_px': 10,
            'shadow': 'soft_ambient',
            'depth_behind_subject': False,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 260,
            'exit_ms': 140,
            'directional_blur': False,
            'default_camera': {'mode': 'pushIn', 'scale': 1.04, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.18, 'driftHz': 0.24},
            'default_transition': {'type': 'dissolve', 'duration': 0.28},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [190, 240],
            'default_jcut_ms': 210,
            'default_punch_in_scale': 1.09,
        },
        'color_grade': {
            'preset': 'warm_editorial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.17,
            'halationOpacity': 0.14,
            'vignetteStrength': 0.18,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'velocity_sfx': False,
            'sfx_headroom_db': -22.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -16.0,
            'music_duck_db': -17.0,
            'target_lufs': -14.0,
        },
    },

    'documentary-depth': {
        'id': 'documentary-depth',
        'version': '1.0',
        'name_ar': 'وثائقي عميق',
        'name_en': 'Documentary Depth',
        'summary_ar': 'عزل عمق سينمائي مع كشيدة عربية ذكية خلف المتحدث وحركة كاميرا وثائقية هادئة وجسور صوتية ناعمة.',
        'summary_en': 'Cinematic rack-focus depth pulls, smart Arabic Kashida behind-subject depth titles, subtle 0.3% handheld documentary drift, warm neutral grain, and J/L audio bridges.',
        'best_for': ['mini_documentary', 'founder_story', 'field_report', 'craft_profile'],
        'signature_macros': ['depth_hook_title', 'lower_third', 'paper_quote', 'camera_punch_in'],
        'font_chains': {
            'display': ['Noto Kufi Arabic', 'Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 800,
            'caption_weight': 400,
            'emphasis_weight': 800,
            'display_size': 122,
            'caption_size': 54,
            'kashida_head_gap': True,
        },
        'captions': {
            'theme': 'one_loud_word',
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'rgba(18,17,15,0.50)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'documentary_depth',
            'tint': 'rgba(18,17,15,0.60)',
            'border_hairline': 'rgba(245,240,232,0.18)',
            'border_radius': 14,
            'glass_blur_px': 14,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
            'head_gap_kashida': True,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 270,
            'exit_ms': 145,
            'directional_blur': False,
            'default_camera': {'mode': 'handheld', 'scale': 1.03, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.30, 'driftHz': 0.24},
            'default_transition': {'type': 'rackFocus', 'duration': 0.32},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [190, 240],
            'default_jcut_ms': 240,
            'default_lcut_ms': 180,
            'default_punch_in_scale': 1.10,
        },
        'color_grade': {
            'preset': 'warm_editorial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.18,
            'halationOpacity': 0.16,
            'vignetteStrength': 0.24,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.35,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'velocity_sfx': False,
            'sfx_headroom_db': -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.5,
            'music_duck_db': -16.5,
            'target_lufs': -14.0,
        },
    },

    'device-showcase': {
        'id': 'device-showcase',
        'version': '1.0',
        'name_ar': 'عرض تطبيقات',
        'name_en': 'Device Showcase',
        'summary_ar': 'عرض ثلاثي الأبعاد أنيق للهواتف والحواسيب مع بطاقات أرقام زجاجية ونقرات صوتية ناعمة حسب السرعة.',
        'summary_en': 'Crisp 3D-tilted phone and laptop device mockups, frosted glass metrics, velocity-driven subtle UI clicks and whooshes, and a clean adaptive dark/light backdrop.',
        'best_for': ['app_demo', 'saas_launch', 'digital_product', 'ui_walkthrough'],
        'signature_macros': ['device_mockup', 'glass_stat_card', 'rtl_checklist', 'pip_mode'],
        'font_chains': {
            'display': ['29LT Bukra', 'DIN Next LT Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Almarai', 'Alexandria', 'Noto Sans Arabic', 'Hacen Beirut'],
            'emphasis': ['29LT Bukra', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 700,
            'caption_weight': 400,
            'emphasis_weight': 700,
            'display_size': 96,
            'caption_size': 52,
        },
        'captions': {
            'theme': 'frosted_pill',
            'max_words_per_chunk': 3,
            'safe_y_pct': 62.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 78.0,
            'accent_bg': 'rgba(16,18,24,0.60)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'device_adaptive_glass',
            'tint': 'rgba(16,18,24,0.58)',
            'border_hairline': 'rgba(255,255,255,0.22)',
            'border_radius': 22,
            'glass_blur_px': 20,
            'shadow': 'soft_ambient',
            'depth_behind_subject': False,
            'adaptive_backdrop': 'auto',
            'device_default_tilt_y': -14.0,
            'device_default_tilt_x': 6.0,
        },
        'motion': {
            'spring_preset': 'snappy_card',
            'enter_ms': 210,
            'exit_ms': 115,
            'directional_blur': True,
            'default_camera': {'mode': 'static', 'scale': 1.0, 'anchorX': 50.0, 'anchorY': 40.0, 'driftAmp': 0.12, 'driftHz': 0.30},
            'default_transition': {'type': 'whipRight', 'duration': 0.22, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 2.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.2,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 220],
            'default_jcut_ms': 180,
            'default_punch_in_scale': 1.08,
        },
        'color_grade': {
            'preset': 'crisp_tech',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.08,
            'halationOpacity': 0.08,
            'vignetteStrength': 0.14,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.20,
        },
        'audio_mix': {
            'sfx_kit': 'clean_tactile',
            'velocity_sfx': True,
            'sfx_headroom_db': -20.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
    },

    'realestate-speedramp': {
        'id': 'realestate-speedramp',
        'version': '1.0',
        'name_ar': 'تور عقاري سبيد-رامب',
        'name_en': 'Real Estate Speed-Ramp Tour',
        'summary_ar': 'تور عقاري عالي الطاقة بإحساس 24 إطار يبدأ بعنوان عمق هندسي خلف المتحدث ثم ينطلق بمونتاج سبيد-رامب إيقاعي متسارع وانتقالات ويب وماتش ناعمة ودرجة ألوان تجارية نقية.',
        'summary_en': 'High-energy 24fps-feel property tour opening with a behind-subject geometric display hook and accelerating beat-synced speed-ramp cuts (1.5–1.8s tightening to 0.45s climax) with directional whip/match transitions.',
        'best_for': ['property_tour', 'luxury_villa_showcase', 'speed_ramp_montage', 'real_estate_hook'],
        'signature_macros': ['depth_hook_title', 'camera_punch_in', 'glass_stat_card', 'lower_third', 'music'],
        'font_chains': {
            'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Alexandria', 'Noto Sans Arabic', 'Cairo', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 900,
            'caption_weight': 400,
            'emphasis_weight': 800,
            'display_size': 128,
            'caption_size': 54,
            'kashida_head_gap': True,
        },
        'captions': {
            'theme': 'one_loud_word',
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'rgba(14,16,20,0.56)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'clean_translucent',
            'tint': 'rgba(14,16,20,0.58)',
            'border_hairline': 'rgba(255,255,255,0.20)',
            'border_radius': 16,
            'glass_blur_px': 16,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
            'head_gap_kashida': True,
        },
        'motion': {
            'spring_preset': 'kinetic_pop',
            'enter_ms': 200,
            'exit_ms': 110,
            'directional_blur': True,
            'target_fps': 24,
            'default_camera': {'mode': 'pushIn', 'scale': 1.06, 'anchorX': 50.0, 'anchorY': 42.0, 'driftAmp': 0.15, 'driftHz': 0.30},
            'default_transition': {'type': 'whipLeft', 'duration': 0.22, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 2.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.0,
            'max_zoom_punches_per_15s': 3,
            'silence_clamp_ms': [180, 220],
            'default_jcut_ms': 180,
            'default_punch_in_scale': 1.14,
            'target_asl_sec': [1.5, 1.8],
            'climax_asl_sec': 0.45,
        },
        'color_grade': {
            'preset': 'clean_commercial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.08,
            'halationOpacity': 0.14,
            'vignetteStrength': 0.16,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.25,
        },
        'audio_mix': {
            'sfx_kit': 'clean_tactile',
            'preferred_sfx': ['whoosh_soft', 'thump_soft', 'riser_soft'],
            'velocity_sfx': True,
            'sfx_headroom_db': -19.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -14.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
        'respect_brand_memory': True,
        'default_palette': {
            'brand_primary': '#0E141B',
            'primary_accent': '#E8C47C',
            'ink': '#FFFFFF',
            'paper_surface': '#F4F1EA',
            'paper_ink': '#15171A',
            'surface': 'rgba(14,16,20,0.58)',
        },
    },

    'walktalk-gold-depth': {
        'id': 'walktalk-gold-depth',
        'version': '1.0',
        'name_ar': 'مشي وحوار عمق ذهبي',
        'name_en': 'Walk-and-Talk Gold Depth',
        'summary_ar': 'أسلوب المشي والحوار بإيقاع متزن وعناوين عمق ذهبية دافئة خلف المتحدث مع كشيدة ذكية وكابشن هامس بالصدر وبطاقات زجاجية وومضة فيلم 35mm دافئة.',
        'summary_en': 'Continuous retreating-gimbal walk-and-talk (2.5–3.2s cadence) with warm cream-gold (#F5E6B8) behind-subject display titles, Smart Arabic Kashida headGap, quiet chest whispers, frosted metric pills, and whipLeft + warm 35mm light-leak bridges.',
        'best_for': ['realtor_walk_and_talk', 'iraqi_property_pitch', 'founder_tour', 'personal_brand_realestate'],
        'signature_macros': ['depth_hook_title', 'glass_stat_card', 'pip_mode', 'editorial_callout', 'lower_third'],
        'font_chains': {
            'display': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 900,
            'caption_weight': 400,
            'emphasis_weight': 800,
            'display_size': 124,
            'caption_size': 52,
            'kashida_head_gap': True,
        },
        'captions': {
            'theme': 'chest_whisper',
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0,
            'accent_bg': 'rgba(20,18,15,0.48)',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'clean_translucent',
            'tint': 'rgba(20,18,15,0.58)',
            'border_hairline': 'rgba(245,230,184,0.28)',
            'border_radius': 18,
            'glass_blur_px': 18,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
            'head_gap_kashida': True,
        },
        'motion': {
            'spring_preset': 'snappy_card',
            'enter_ms': 230,
            'exit_ms': 120,
            'directional_blur': True,
            'target_fps': 30,
            'default_camera': {'mode': 'pullOut', 'scale': 1.05, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.25, 'driftHz': 0.26},
            'default_transition': {'type': 'lightLeak', 'duration': 0.30, 'sfx': 'whoosh_soft'},
            'secondary_transition': {'type': 'whipLeft', 'duration': 0.24, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 2.8,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.5,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 230],
            'default_jcut_ms': 200,
            'default_punch_in_scale': 1.11,
            'target_asl_sec': [2.5, 3.2],
        },
        'color_grade': {
            'preset': 'warm_editorial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.12,
            'halationOpacity': 0.18,
            'vignetteStrength': 0.18,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'preferred_sfx': ['whoosh_soft', 'pop_subtle', 'tick_muted', 'riser_soft'],
            'velocity_sfx': True,
            'sfx_headroom_db': -20.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -16.0,
            'music_duck_db': -17.0,
            'target_lufs': -14.0,
        },
        'respect_brand_memory': True,
        'default_palette': {
            'brand_primary': '#1C1915',
            'primary_accent': '#F5E6B8',
            'ink': '#F8F5EE',
            'paper_surface': '#F6F1E6',
            'paper_ink': '#1A1815',
            'surface': 'rgba(20,18,15,0.58)',
        },
    },

    'luxury-serif-authority': {
        'id': 'luxury-serif-authority',
        'version': '1.0',
        'name_ar': 'سلطة تحريرية فاخرة',
        'name_en': 'Luxury Serif Authority',
        'summary_ar': 'إخراج تحريري فخم بخط كوفي-تحريري رصين خلف المتحدث وتنقل متعدد المواقع مع كابشن هامس وإطارات خط شعرة وبطاقات مقارنة زجاجية داكنة وانتقالات فوكس ناعمة.',
        'summary_en': 'Magazine-grade multi-location authority cadence (2.8–3.5s) pairing high-contrast Kufam/Cairo/Gilda Display typography behind the subject, whisper chest captions, 1px hairline frames, dual frosted dark-glass comparison cards, and rack-focus + exposure-bloom transitions.',
        'best_for': ['broker_authority', 'market_analysis_arabic', 'luxury_advisory', 'high_ticket_realestate'],
        'signature_macros': ['depth_hook_title', 'glass_stat_card', 'hairline_frame', 'rtl_checklist', 'lower_third'],
        'font_chains': {
            'display': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Kufam', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        },
        'typography': {
            **_BASE_ARABIC_TYPOGRAPHY,
            'display_weight': 800,
            'caption_weight': 300,
            'emphasis_weight': 700,
            'display_size': 114,
            'caption_size': 50,
            'accent_period': True,
            'kashida_head_gap': True,
        },
        'captions': {
            'theme': 'chest_whisper',
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0,
            'accent_bg': 'transparent',
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': 'hairline_editorial',
            'tint': 'rgba(20,20,20,0.64)',
            'border_hairline': 'rgba(245,243,238,0.30)',
            'border_width': 1.0,
            'border_radius': 10,
            'callout_frame_style': 'corner_ticks',
            'corner_ticks': True,
            'glass_blur_px': 18,
            'shadow': 'soft_ambient',
            'depth_behind_subject': True,
            'head_gap_kashida': True,
        },
        'motion': {
            'spring_preset': 'editorial_settle',
            'enter_ms': 260,
            'exit_ms': 140,
            'directional_blur': False,
            'target_fps': 30,
            'default_camera': {'mode': 'pullOut', 'scale': 1.04, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.18, 'driftHz': 0.24},
            'default_transition': {'type': 'rackFocus', 'duration': 0.32, 'sfx': 'whoosh_soft'},
            'secondary_transition': {'type': 'lightLeak', 'duration': 0.30, 'sfx': 'whoosh_soft'},
        },
        'pacing_guardrails': {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [190, 240],
            'default_jcut_ms': 220,
            'default_punch_in_scale': 1.09,
            'target_asl_sec': [2.8, 3.5],
        },
        'color_grade': {
            'preset': 'clean_commercial',
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': 0.15,
            'halationOpacity': 0.15,
            'vignetteStrength': 0.20,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.32,
        },
        'audio_mix': {
            'sfx_kit': 'organic_minimal',
            'preferred_sfx': ['whoosh_soft', 'tick_muted', 'riser_soft', 'pop_subtle'],
            'velocity_sfx': False,
            'sfx_headroom_db': -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -16.5,
            'music_duck_db': -17.5,
            'target_lufs': -14.0,
        },
        'respect_brand_memory': True,
        'default_palette': {
            'brand_primary': '#141414',
            'primary_accent': '#D4B475',
            'ink': '#FFFFFF',
            'paper_surface': '#F4F0E8',
            'paper_ink': '#171615',
            'surface': 'rgba(20,20,20,0.64)',
        },
    },
}

BUILTIN_STYLE_PACKS: dict[str, dict[str, Any]] = _PACK_DEFINITIONS


def _clean_hex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    m = _HEX_RE.search(value.strip())
    return m.group(0).upper() if m else None


def _hex_luminance(hex_color: str) -> float:
    h = hex_color.lstrip('#')
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def extract_brand_palette(project_memory: dict[str, Any] | None) -> dict[str, Any]:
    """Extract per-project brand colors with strict precedence and zero cross-brand bleed.

    Accepts any standard Sadeq Studio memory/project representation:
    - project_memory.context(p) -> render_style.colors
    - project dict -> profile.colors
    - direct dict -> colors / primary_accent / brand_colors
    - pinned overrides / identity.style containing explicit #RRGGBB hex tokens
    """
    palette = copy.deepcopy(_NEUTRAL_PALETTE)
    if not isinstance(project_memory, dict) or not project_memory:
        return palette

    # 1. Explicit structured color fields (highest precedence)
    explicit_accent = _clean_hex(
        project_memory.get('primary_accent')
        or project_memory.get('brand_accent')
        or project_memory.get('accent')
    )
    explicit_primary = _clean_hex(
        project_memory.get('brand_primary')
        or project_memory.get('primary')
    )

    color_list: list[str] = []
    for candidate in (
        project_memory.get('brand_colors'),
        project_memory.get('colors'),
        (project_memory.get('render_style') or {}).get('colors') if isinstance(project_memory.get('render_style'), dict) else None,
        (project_memory.get('profile') or {}).get('colors') if isinstance(project_memory.get('profile'), dict) else None,
        project_memory.get('profile_colors'),
    ):
        if isinstance(candidate, list):
            parsed = [c for c in (_clean_hex(x) for x in candidate) if c]
            if parsed:
                color_list = parsed
                break
        elif isinstance(candidate, dict):
            explicit_accent = explicit_accent or _clean_hex(candidate.get('accent') or candidate.get('primary_accent'))
            explicit_primary = explicit_primary or _clean_hex(candidate.get('primary') or candidate.get('background'))

    # 2. Fallback: explicit #RRGGBB hexes pinned in project_memory identity/overrides.style
    if not explicit_accent and not color_list:
        for text_blob in (
            (project_memory.get('overrides') or {}).get('style') if isinstance(project_memory.get('overrides'), dict) else None,
            (project_memory.get('identity') or {}).get('style') if isinstance(project_memory.get('identity'), dict) else None,
            project_memory.get('project_notes'),
        ):
            if isinstance(text_blob, str) and text_blob:
                found = [m.upper() for m in _HEX_RE.findall(text_blob)]
                if found:
                    color_list = found
                    break

    if color_list:
        # Sadeq Studio convention: colors = [base/primary, accent] (e.g. ['#001122', '#ff5500'])
        if len(color_list) >= 2:
            brand_primary = explicit_primary or color_list[0]
            brand_accent = explicit_accent or color_list[1]
        else:
            brand_primary = explicit_primary or color_list[0]
            brand_accent = explicit_accent or color_list[0]
        palette['brand_primary'] = brand_primary
        palette['primary_accent'] = brand_accent
        palette['accent_source'] = 'project_memory'
        # Keep paper card surface subtle/readable while respecting light brand bases
        if _hex_luminance(brand_primary) >= 0.72:
            palette['paper_surface'] = brand_primary
    elif explicit_accent or explicit_primary:
        if explicit_primary:
            palette['brand_primary'] = explicit_primary
        if explicit_accent:
            palette['primary_accent'] = explicit_accent
        elif explicit_primary:
            palette['primary_accent'] = explicit_primary
        palette['accent_source'] = 'project_memory'

    # Respect explicit surface/ink overrides if supplied in project_memory.colors dict
    colors_obj = project_memory.get('colors')
    if isinstance(colors_obj, dict):
        if _clean_hex(colors_obj.get('ink')):
            palette['ink'] = _clean_hex(colors_obj['ink'])
        if isinstance(colors_obj.get('surface'), str) and colors_obj['surface'].strip():
            palette['surface'] = colors_obj['surface'].strip()

    return palette


def _resolve_chain(
    chain: list[str],
    weight: int,
    extra_font_dirs: Iterable[str] | None = None,
    preferred_override: str | None = None,
) -> dict[str, Any]:
    ordered = ([preferred_override] if preferred_override else []) + [f for f in chain if f != preferred_override]
    primary = ordered[0]
    fallbacks = ordered[1:] + ['Alexandria', 'Hacen Beirut']
    try:
        resolved = typography.resolve_font(primary, weight=weight, fallbacks=fallbacks, extra_dirs=extra_font_dirs)
        return {
            'family': resolved['family'],
            'path': str(resolved['path']),
            'weight': resolved['weight'],
            'requested_weight': weight,
            'variable': resolved['variable'],
            'weight_range': list(resolved['weight_range']),
            'arabic': resolved['arabic'],
            'fallback_used': resolved['fallback_used'],
            'chain': ordered,
        }
    except ValueError:
        return {
            'family': primary,
            'path': None,
            'weight': weight,
            'requested_weight': weight,
            'variable': False,
            'weight_range': [weight, weight],
            'arabic': True,
            'fallback_used': True,
            'chain': ordered,
        }


def _extract_preferred_font(project_memory: dict[str, Any] | None) -> str | None:
    if not isinstance(project_memory, dict):
        return None
    for candidate in (
        project_memory.get('preferred_font'),
        (project_memory.get('typography') or {}).get('font') if isinstance(project_memory.get('typography'), dict) else None,
        (project_memory.get('render_style') or {}).get('font') if isinstance(project_memory.get('render_style'), dict) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            # Do not override the pack's rich typography solely because project profile still holds
            # the untouched legacy default 'Hacen Beirut' unless explicitly marked pinned.
            if candidate.strip() == 'Hacen Beirut' and not project_memory.get('pin_font'):
                continue
            return candidate.strip()
    return None


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num or num in (float('inf'), float('-inf')):
        return default
    return max(low, min(high, num))


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    return int(round(_clamp_float(value, float(low), float(high), float(default))))


def custom_style_packs_dir(data_dir: str | Path) -> Path:
    """Return `<data_dir>/style-packs` path for persisted custom Style Packs."""
    return Path(data_dir).expanduser() / 'style-packs'


def sanitize_custom_pack_id(raw_id: str | None, fallback_name: str = '') -> str:
    """Sanitize a user/extracted pack identifier into a safe `custom-<slug>` ID."""
    seed = str(raw_id or '').strip() or str(fallback_name or '').strip()
    lowered = seed.lower()
    if lowered.startswith('custom-'):
        lowered = lowered[len('custom-'):]
    slug = re.sub(r'[^a-z0-9]+', '-', lowered).strip('-')
    if not slug:
        digest = hashlib.sha256((seed or 'custom-style').encode('utf-8')).hexdigest()[:8]
        slug = f'style-{digest}'
    slug = slug[:48].strip('-') or 'style'
    return f'custom-{slug}'


def _normalize_custom_pack(raw_pack: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Validate required fields and enforce Sadeq Studio RTL + safe-zone guardrails."""
    if not isinstance(raw_pack, dict):
        raise ValueError('Custom style pack must be a JSON object')

    raw_id = raw_pack.get('id')
    if isinstance(raw_id, str) and raw_id.strip() in _PACK_DEFINITIONS:
        raise ValueError(f'Cannot overwrite built-in style pack {raw_id.strip()!r}')

    name_en = str(raw_pack.get('name_en') or raw_pack.get('name') or '').strip()
    name_ar = str(raw_pack.get('name_ar') or '').strip()
    if not name_en and not name_ar:
        raise ValueError('Custom style pack requires non-empty name_en or name_ar')
    if not name_en:
        name_en = name_ar
    if not name_ar:
        name_ar = name_en

    if strict:
        for req_section in ('typography', 'captions', 'surface', 'motion'):
            if not isinstance(raw_pack.get(req_section), dict):
                raise ValueError(f'Custom style pack requires object field {req_section!r}')

    pack_id = sanitize_custom_pack_id(
        raw_id if isinstance(raw_id, str) and raw_id.strip() else None,
        fallback_name=name_en or name_ar,
    )

    raw_chains = raw_pack.get('font_chains') if isinstance(raw_pack.get('font_chains'), dict) else {}
    font_chains: dict[str, list[str]] = {}
    for role, default_chain in _DEFAULT_FONT_CHAINS.items():
        cand = raw_chains.get(role)
        if isinstance(cand, list):
            cleaned = [str(f).strip() for f in cand if isinstance(f, str) and str(f).strip()]
            font_chains[role] = cleaned or list(default_chain)
        else:
            font_chains[role] = list(default_chain)

    raw_typo = raw_pack.get('typography') if isinstance(raw_pack.get('typography'), dict) else {}
    typography_cfg: dict[str, Any] = {
        **raw_typo,
        **_BASE_ARABIC_TYPOGRAPHY,
        'display_weight': _clamp_int(raw_typo.get('display_weight'), 100, 900, 800),
        'caption_weight': _clamp_int(raw_typo.get('caption_weight'), 100, 900, 400),
        'emphasis_weight': _clamp_int(raw_typo.get('emphasis_weight'), 100, 900, 800),
        'display_size': _clamp_int(raw_typo.get('display_size'), 48, 180, 110),
        'caption_size': _clamp_int(raw_typo.get('caption_size'), 32, 96, 54),
    }

    raw_caps = raw_pack.get('captions') if isinstance(raw_pack.get('captions'), dict) else {}
    cap_theme = str(raw_caps.get('theme') or 'one_loud_word').strip()
    if cap_theme not in _VALID_CAPTION_THEMES:
        cap_theme = 'one_loud_word'
    max_width_pct = round(_clamp_float(raw_caps.get('max_width_pct'), 30.0, 78.0, 76.0), 2)
    safe_x_max = 85.0
    max_center_x = safe_x_max - max_width_pct / 2.0
    x_pct = round(_clamp_float(raw_caps.get('x_pct'), 10.0, max_center_x, min(46.0, max_center_x)), 2)
    safe_y_pct = round(_clamp_float(raw_caps.get('safe_y_pct'), 56.0, 70.0, 63.0), 2)
    captions_cfg: dict[str, Any] = {
        **raw_caps,
        'theme': cap_theme,
        'max_words_per_chunk': _clamp_int(raw_caps.get('max_words_per_chunk'), 2, 4, 3),
        'safe_y_pct': safe_y_pct,
        'safe_y_range': [56.0, 70.0],
        'safe_x_max_pct': safe_x_max,
        'x_pct': x_pct,
        'max_width_pct': max_width_pct,
        'accent_bg': str(raw_caps.get('accent_bg') or 'rgba(18,18,20,0.54)').strip(),
        'isolation': True,
        'line_height': 1.42,
    }

    raw_surface = raw_pack.get('surface') if isinstance(raw_pack.get('surface'), dict) else {}
    shadow_mode = str(raw_surface.get('shadow') or 'soft_ambient').strip()
    if shadow_mode not in _VALID_SHADOW_MODES:
        shadow_mode = 'soft_ambient'
    surface_cfg: dict[str, Any] = {
        **raw_surface,
        'mode': str(raw_surface.get('mode') or 'clean_translucent').strip(),
        'tint': str(raw_surface.get('tint') or 'rgba(18,18,20,0.58)').strip(),
        'border_hairline': str(raw_surface.get('border_hairline') or 'rgba(255,255,255,0.18)').strip(),
        'border_radius': _clamp_int(raw_surface.get('border_radius'), 0, 48, 16),
        'glass_blur_px': _clamp_int(raw_surface.get('glass_blur_px'), 0, 40, 16),
        'shadow': shadow_mode,
        'depth_behind_subject': bool(raw_surface.get('depth_behind_subject', False)),
    }

    raw_motion = raw_pack.get('motion') if isinstance(raw_pack.get('motion'), dict) else {}
    spring_preset = str(raw_motion.get('spring_preset') or 'editorial_settle').strip()
    if spring_preset not in _VALID_SPRING_PRESETS:
        spring_preset = 'editorial_settle'
    raw_cam = raw_motion.get('default_camera') if isinstance(raw_motion.get('default_camera'), dict) else {}
    cam_mode = str(raw_cam.get('mode') or 'handheld').strip()
    if cam_mode not in _VALID_CAMERA_MODES:
        cam_mode = 'handheld'
    default_camera = {
        'mode': cam_mode,
        'scale': round(_clamp_float(raw_cam.get('scale'), 1.0, 1.35, 1.03 if cam_mode != 'static' else 1.0), 4),
        'anchorX': round(_clamp_float(raw_cam.get('anchorX'), 0.0, 100.0, 50.0), 2),
        'anchorY': round(_clamp_float(raw_cam.get('anchorY'), 0.0, 100.0, 38.0), 2),
        'driftAmp': round(_clamp_float(raw_cam.get('driftAmp'), 0.0, 1.5, 0.25 if cam_mode == 'handheld' else 0.0), 4),
        'driftHz': round(_clamp_float(raw_cam.get('driftHz'), 0.05, 1.5, 0.28), 4),
    }
    raw_tr = raw_motion.get('default_transition') if isinstance(raw_motion.get('default_transition'), dict) else {}
    tr_type = str(raw_tr.get('type') or 'cut').strip()
    if tr_type not in _VALID_TRANSITION_TYPES:
        tr_type = 'cut'
    default_transition: dict[str, Any] = {
        'type': tr_type,
        'duration': round(_clamp_float(raw_tr.get('duration'), 0.0, 1.5, 0.0 if tr_type == 'cut' else 0.26), 3),
    }
    if isinstance(raw_tr.get('sfx'), str) and raw_tr['sfx'].strip():
        default_transition['sfx'] = raw_tr['sfx'].strip()
    motion_cfg: dict[str, Any] = {
        'spring_preset': spring_preset,
        'enter_ms': _clamp_int(raw_motion.get('enter_ms'), 120, 600, 240),
        'exit_ms': _clamp_int(raw_motion.get('exit_ms'), 80, 400, 130),
        'directional_blur': bool(raw_motion.get('directional_blur', False)),
        'default_camera': default_camera,
        'default_transition': default_transition,
    }

    raw_guard = raw_pack.get('pacing_guardrails') if isinstance(raw_pack.get('pacing_guardrails'), dict) else {}
    raw_clamp = raw_guard.get('silence_clamp_ms')
    if isinstance(raw_clamp, (list, tuple)) and len(raw_clamp) >= 2:
        c_lo = _clamp_int(raw_clamp[0], 180, 240, 180)
        c_hi = _clamp_int(raw_clamp[1], 180, 240, 240)
        if c_lo > c_hi:
            c_lo, c_hi = c_hi, c_lo
    else:
        c_lo, c_hi = 180, 240
    pacing_guardrails = {
        'min_gap_between_cards_sec': round(_clamp_float(raw_guard.get('min_gap_between_cards_sec'), 1.5, 10.0, 3.0), 2),
        'breathing_valley_interval_sec': round(_clamp_float(raw_guard.get('breathing_valley_interval_sec'), 6.0, 30.0, 12.0), 2),
        'breathing_valley_min_sec': round(_clamp_float(raw_guard.get('breathing_valley_min_sec'), 1.5, 8.0, 2.5), 2),
        'max_zoom_punches_per_15s': _clamp_int(raw_guard.get('max_zoom_punches_per_15s'), 1, 4, 2),
        'silence_clamp_ms': [c_lo, c_hi],
        'default_jcut_ms': _clamp_int(raw_guard.get('default_jcut_ms'), 0, 600, 200),
        'default_punch_in_scale': round(_clamp_float(raw_guard.get('default_punch_in_scale'), 1.02, 1.30, 1.11), 3),
    }

    raw_grade = raw_pack.get('color_grade') if isinstance(raw_pack.get('color_grade'), dict) else {}
    grade_preset = str(raw_grade.get('preset') or 'natural').strip()
    if grade_preset not in _VALID_COLOR_PRESETS:
        grade_preset = 'natural'
    color_grade = {
        'preset': grade_preset,
        'match_footage_white_balance': bool(raw_grade.get('match_footage_white_balance', True)),
        'match_black_floor': bool(raw_grade.get('match_black_floor', True)),
    }

    raw_finish = raw_pack.get('film_finish') if isinstance(raw_pack.get('film_finish'), dict) else {}
    film_finish = {
        'grainOpacity': round(_clamp_float(raw_finish.get('grainOpacity'), 0.0, 0.5, 0.14), 3),
        'halationOpacity': round(_clamp_float(raw_finish.get('halationOpacity'), 0.0, 0.5, 0.12), 3),
        'vignetteStrength': round(_clamp_float(raw_finish.get('vignetteStrength'), 0.0, 0.6, 0.18), 3),
        'matchWhiteBalance': bool(raw_finish.get('matchWhiteBalance', True)),
        'matchBlackFloor': bool(raw_finish.get('matchBlackFloor', True)),
        'lutPath': str(raw_finish['lutPath']).strip() if isinstance(raw_finish.get('lutPath'), str) and raw_finish['lutPath'].strip() else None,
        'lutStrength': round(_clamp_float(raw_finish.get('lutStrength'), 0.0, 1.0, 0.30), 3),
    }

    raw_audio = raw_pack.get('audio_mix') if isinstance(raw_pack.get('audio_mix'), dict) else {}
    audio_mix: dict[str, Any] = {
        'sfx_kit': str(raw_audio.get('sfx_kit') or 'organic_minimal').strip(),
        'velocity_sfx': bool(raw_audio.get('velocity_sfx', False)),
        'sfx_headroom_db': round(_clamp_float(raw_audio.get('sfx_headroom_db'), -24.0, -18.0, -20.0), 2),
        'sfx_range_db': [-24.0, -18.0],
        'sfx_pitch_jitter': round(_clamp_float(raw_audio.get('sfx_pitch_jitter'), 0.0, 0.10, 0.04), 4),
        'music_volume_db': round(_clamp_float(raw_audio.get('music_volume_db'), -36.0, -6.0, -15.0), 2),
        'music_duck_db': round(_clamp_float(raw_audio.get('music_duck_db'), -30.0, -6.0, -16.0), 2),
        'target_lufs': round(_clamp_float(raw_audio.get('target_lufs'), -18.0, -10.0, -14.0), 1),
    }

    best_for = raw_pack.get('best_for')
    if isinstance(best_for, list):
        best_for_clean = [str(x).strip() for x in best_for if str(x).strip()][:12] or ['custom_style']
    else:
        best_for_clean = ['custom_style']

    sig_macros = raw_pack.get('signature_macros')
    if isinstance(sig_macros, list):
        sig_macros_clean = [str(x).strip() for x in sig_macros if str(x).strip()][:10] or ['depth_hook_title', 'glass_stat_card']
    else:
        sig_macros_clean = ['depth_hook_title', 'glass_stat_card']

    normalized: dict[str, Any] = {
        'id': pack_id,
        'version': str(raw_pack.get('version') or '1.0'),
        'custom': True,
        'origin': str(raw_pack.get('origin') or 'custom_user').strip(),
        'name_ar': name_ar,
        'name_en': name_en,
        'summary_ar': str(raw_pack.get('summary_ar') or f'ستايل مخصص: {name_ar}').strip(),
        'summary_en': str(raw_pack.get('summary_en') or f'Custom Sadeq Studio style pack: {name_en}').strip(),
        'best_for': best_for_clean,
        'signature_macros': sig_macros_clean,
        'font_chains': font_chains,
        'typography': typography_cfg,
        'captions': captions_cfg,
        'surface': surface_cfg,
        'motion': motion_cfg,
        'pacing_guardrails': pacing_guardrails,
        'color_grade': color_grade,
        'film_finish': film_finish,
        'audio_mix': audio_mix,
        'respect_brand_memory': bool(raw_pack.get('respect_brand_memory', True)),
    }

    if isinstance(raw_pack.get('extracted_palette'), dict):
        ep = raw_pack['extracted_palette']
        clean_ep: dict[str, Any] = {}
        for k in ('brand_primary', 'primary_accent', 'ink', 'p5_hex', 'p95_hex', 'paper_surface', 'paper_ink'):
            hx = _clean_hex(ep.get(k))
            if hx:
                clean_ep[k] = hx
        if isinstance(ep.get('surface'), str) and ep['surface'].strip():
            clean_ep['surface'] = ep['surface'].strip()
        if clean_ep:
            normalized['extracted_palette'] = clean_ep

    if isinstance(raw_pack.get('extracted_metrics'), dict):
        normalized['extracted_metrics'] = copy.deepcopy(raw_pack['extracted_metrics'])
    if isinstance(raw_pack.get('contact_sheet_path'), str) and raw_pack['contact_sheet_path'].strip():
        normalized['contact_sheet_path'] = raw_pack['contact_sheet_path'].strip()
    if isinstance(raw_pack.get('source_info'), dict):
        normalized['source_info'] = copy.deepcopy(raw_pack['source_info'])
    if isinstance(raw_pack.get('created_at'), str) and raw_pack['created_at'].strip():
        normalized['created_at'] = raw_pack['created_at'].strip()
    if isinstance(raw_pack.get('updated_at'), str) and raw_pack['updated_at'].strip():
        normalized['updated_at'] = raw_pack['updated_at'].strip()

    return normalized


_CUSTOM_PACKS_CACHE: dict[str, tuple[tuple[Any, ...], dict[str, dict[str, Any]]]] = {}


def load_custom_style_packs(data_dir: str | Path | None) -> dict[str, dict[str, Any]]:
    """Load persisted custom Style Packs from `<data_dir>/style-packs/*.json`.

    Corrupt or malformed JSON files are gracefully skipped so one bad file never
    breaks Studio startup or built-in packs. Uses an mtime+size key cache for <1ms reads.
    """
    if not data_dir:
        return {}
    packs_dir = custom_style_packs_dir(data_dir)
    if not packs_dir.is_dir():
        return {}

    try:
        entries = sorted(packs_dir.glob('*.json'), key=lambda p: p.name.casefold())
        dir_key = str(packs_dir.resolve())
        sig = tuple(
            (p.name, st.st_mtime_ns, st.st_size)
            for p in entries
            if p.is_file() and not p.name.startswith('.')
            for st in (p.stat(),)
        )
        cached = _CUSTOM_PACKS_CACHE.get(dir_key)
        if cached is not None and cached[0] == sig:
            return copy.deepcopy(cached[1])
    except OSError:
        return {}

    loaded: dict[str, dict[str, Any]] = {}

    for path in entries:
        if not path.is_file() or path.name.startswith('.'):
            continue
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(raw, dict):
                continue
            pack = _normalize_custom_pack(raw, strict=True)
            pid = pack['id']
            if pid in _PACK_DEFINITIONS:
                continue
            loaded[pid] = pack
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    _CUSTOM_PACKS_CACHE[dir_key] = (sig, copy.deepcopy(loaded))
    return loaded


def save_custom_style_pack(data_dir: str | Path, pack_dict: dict[str, Any]) -> dict[str, Any]:
    """Validate, enforce guardrails on, and atomically save a custom Style Pack JSON."""
    if not data_dir:
        raise ValueError('data_dir is required to save a custom style pack')
    _CUSTOM_PACKS_CACHE.clear()

    normalized = _normalize_custom_pack(pack_dict, strict=True)
    now_iso = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    normalized.setdefault('created_at', now_iso)
    normalized['updated_at'] = now_iso

    packs_dir = custom_style_packs_dir(data_dir)
    packs_dir.mkdir(parents=True, exist_ok=True)
    target = packs_dir / f"{normalized['id']}.json"

    payload = json.dumps(normalized, ensure_ascii=False, indent=2) + '\n'
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            dir=str(packs_dir),
            prefix=f".{normalized['id']}.",
            suffix='.tmp',
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return copy.deepcopy(normalized)


def delete_custom_style_pack(data_dir: str | Path, pack_id: str) -> bool:
    """Delete a persisted custom Style Pack JSON. Refuses to delete built-in packs."""
    if not isinstance(pack_id, str) or not pack_id.strip():
        raise ValueError('pack_id must be a non-empty string')
    pid = pack_id.strip()
    if pid in _PACK_DEFINITIONS:
        raise ValueError(f'Cannot delete built-in style pack {pid!r}')
    if not _SAFE_PACK_ID_RE.fullmatch(pid):
        raise ValueError(f'Invalid custom style pack id {pid!r}')
    if not data_dir:
        raise ValueError('data_dir is required to delete a custom style pack')

    target = custom_style_packs_dir(data_dir) / f'{pid}.json'
    if not target.is_file():
        return False
    target.unlink()
    return True


def has_style_pack(pack_id: Any, data_dir: str | Path | None = None) -> bool:
    """Return True if `pack_id` is a built-in pack, legacy alias, or saved custom pack in `data_dir`."""
    if not isinstance(pack_id, str) or not pack_id.strip():
        return False
    pid = pack_id.strip()
    if pid in _PACK_DEFINITIONS or pid in LEGACY_STYLE_PACK_ALIASES:
        return True
    if data_dir is not None:
        return pid in load_custom_style_packs(data_dir)
    return False


def _resolve_pack_palette(pack: dict[str, Any], project_memory: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve effective palette enforcing strict project-memory precedence when enabled."""
    palette = extract_brand_palette(project_memory)
    fallback_palette = pack.get('extracted_palette')
    fallback_source = 'extracted_reference'
    if not isinstance(fallback_palette, dict) or not fallback_palette:
        fallback_palette = pack.get('default_palette')
        fallback_source = 'pack_default'
    if isinstance(fallback_palette, dict) and fallback_palette:
        respect_brand = bool(pack.get('respect_brand_memory', True))
        if palette['accent_source'] != 'project_memory' or not respect_brand:
            if _clean_hex(fallback_palette.get('brand_primary')):
                palette['brand_primary'] = _clean_hex(fallback_palette['brand_primary'])
            if _clean_hex(fallback_palette.get('primary_accent')):
                palette['primary_accent'] = _clean_hex(fallback_palette['primary_accent'])
            if _clean_hex(fallback_palette.get('ink')):
                palette['ink'] = _clean_hex(fallback_palette['ink'])
            if isinstance(fallback_palette.get('surface'), str) and fallback_palette['surface'].strip():
                palette['surface'] = fallback_palette['surface'].strip()
            if _clean_hex(fallback_palette.get('paper_surface')):
                palette['paper_surface'] = _clean_hex(fallback_palette['paper_surface'])
            if _clean_hex(fallback_palette.get('paper_ink')):
                palette['paper_ink'] = _clean_hex(fallback_palette['paper_ink'])
            palette['accent_source'] = fallback_source
    return palette


def list_style_packs(
    include_details: bool | dict[str, Any] | None = False,
    project_memory: dict[str, Any] | str | Path | None = None,
    data_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return compact metadata for all 12 built-in Style Packs plus custom packs when `data_dir` is provided."""
    # Support both list_style_packs(include_details=...) and list_style_packs(project_memory, data_dir)
    if isinstance(include_details, dict) and project_memory is None:
        project_memory = include_details
        include_details = False
    elif include_details is None:
        include_details = False
    if isinstance(project_memory, (str, Path)) and data_dir is None:
        data_dir = project_memory
        project_memory = None

    details_flag = bool(include_details)
    mem = project_memory if isinstance(project_memory, dict) else None

    ordered_packs: list[tuple[dict[str, Any], bool]] = [
        (_PACK_DEFINITIONS[pid], False) for pid in STYLE_PACK_IDS
    ]
    if data_dir is not None:
        custom_packs = load_custom_style_packs(data_dir)
        for cid in sorted(custom_packs):
            ordered_packs.append((custom_packs[cid], True))

    rows: list[dict[str, Any]] = []
    for raw, is_custom in ordered_packs:
        row: dict[str, Any] = {
            'id': raw['id'],
            'name_ar': raw['name_ar'],
            'name_en': raw['name_en'],
            'summary_ar': raw['summary_ar'],
            'summary_en': raw['summary_en'],
            'best_for': list(raw['best_for']),
            'caption_theme': raw['captions']['theme'],
            'signature_macros': list(raw['signature_macros']),
            'default_transition': raw['motion']['default_transition']['type'],
            'depth_behind_subject': raw['surface']['depth_behind_subject'],
            'custom': is_custom,
            'origin': raw.get('origin', 'builtin') if is_custom else 'builtin',
        }
        if is_custom and raw.get('contact_sheet_path'):
            row['contact_sheet_path'] = raw['contact_sheet_path']
        if mem is not None or details_flag:
            row['palette'] = _resolve_pack_palette(raw, mem)
        if details_flag:
            row['fonts'] = copy.deepcopy(raw['font_chains'])
            row['pacing_guardrails'] = copy.deepcopy(raw['pacing_guardrails'])
            row['captions'] = copy.deepcopy(raw['captions'])
            if is_custom and isinstance(raw.get('extracted_metrics'), dict):
                row['extracted_metrics'] = copy.deepcopy(raw['extracted_metrics'])
        rows.append(row)
    return rows


def get_style_pack(
    pack_id: str,
    project_memory: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
    *,
    extra_font_dirs: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Return a deep-copied, locally font-resolved, brand-bound Style Pack (built-in or custom)."""
    pid = pack_id.strip() if isinstance(pack_id, str) else ''
    raw_pack: dict[str, Any] | None = None
    is_custom = False
    if pid in _PACK_DEFINITIONS:
        raw_pack = _PACK_DEFINITIONS[pid]
    else:
        if data_dir is not None:
            custom_packs = load_custom_style_packs(data_dir)
            if pid in custom_packs:
                raw_pack = custom_packs[pid]
                is_custom = True
        if raw_pack is None and pid in LEGACY_STYLE_PACK_ALIASES:
            raw_pack = _PACK_DEFINITIONS[LEGACY_STYLE_PACK_ALIASES[pid]]

    if raw_pack is None:
        raise ValueError(f'Unknown style pack {pack_id!r}; expected one of {STYLE_PACK_IDS}')

    pack = copy.deepcopy(raw_pack)
    pack['custom'] = is_custom
    pack.setdefault('origin', 'custom_user' if is_custom else 'builtin')
    pack.setdefault('respect_brand_memory', True)

    palette = _resolve_pack_palette(pack, project_memory)
    preferred_font = _extract_preferred_font(project_memory)

    typo = pack['typography']
    chains = pack['font_chains']

    resolved_display = _resolve_chain(chains['display'], typo['display_weight'], extra_font_dirs, preferred_override=preferred_font)
    resolved_caption = _resolve_chain(chains['caption'], typo['caption_weight'], extra_font_dirs)
    resolved_emphasis = _resolve_chain(chains['emphasis'], typo['emphasis_weight'], extra_font_dirs, preferred_override=preferred_font)
    resolved_latin = _resolve_chain(chains['latin'], typo['caption_weight'], extra_font_dirs)

    pack['palette'] = palette
    pack['resolved_fonts'] = {
        'display': resolved_display,
        'caption': resolved_caption,
        'emphasis': resolved_emphasis,
        'latin': resolved_latin,
    }
    pack['typography']['display_font'] = resolved_display['family']
    pack['typography']['caption_font'] = resolved_caption['family']
    pack['typography']['emphasis_font'] = resolved_emphasis['family']
    pack['typography']['latin_font'] = resolved_latin['family']

    # Bind brand accent into captions & surfaces without leaking across projects
    pack['captions']['font'] = resolved_caption['family']
    pack['captions']['emphasisFont'] = resolved_emphasis['family']
    pack['captions']['fontWeight'] = typo['caption_weight']
    pack['captions']['emphasisWeight'] = typo['emphasis_weight']
    pack['captions']['fontSize'] = typo['caption_size']
    pack['captions']['color'] = palette['ink']
    pack['captions']['emphasisColor'] = palette['primary_accent']

    pack['surface']['accent_color'] = palette['primary_accent']
    pack['surface']['brand_primary'] = palette['brand_primary']
    pack['surface']['ink'] = palette['ink']

    # Unique resolved font family names for css_font_faces()
    pack['font_families'] = list(dict.fromkeys([
        resolved_display['family'],
        resolved_caption['family'],
        resolved_emphasis['family'],
        resolved_latin['family'],
    ]))
    return pack
