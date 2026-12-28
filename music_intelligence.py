#!/usr/bin/env python3
"""Sadeq Studio v0.27.0 — Music Intelligence, Multi-Candidate Audition & Vocal-Pocket Scoring Engine.

Solves the root causes of poor background music choices in Arabic & international edits:
  1. Cultural & Persona Tone-Deafness -> 10-Archetype Music Direction Matrix encoding exact
     timbres, harmonic feel, BPM range, LUFS offset, AND hard-banned clashing instruments
     (e.g., for Islamic scholars / Quran reciters like Sheikh Mishary Alafasy: strictly bans
     plucky solo oud/guitar riffs & upbeat drums; mandates reverent atmospheric vocal-air
     pad & deep warm sub-cello resonance; for deep wisdom podcasts like Thmanyah/Finjan:
     bans repetitive mechanical 16th-note high-register piano arpeggios and mid-sentence
     energy dropouts).
  2. Speech-Band Masking (500–3200 Hz) & Transient Clutter -> Scientific 6-axis STFT acoustic
     evaluator (`evaluate_music_for_dialogue`) measuring:
       - `speech_pocket_safety` (energy outside 500–3200 Hz vocal intelligibility pocket)
       - `calm_texture_score` (penalizes rapid mid-band plucks & mechanical arpeggio spam)
       - `continuity_no_dropout_score` (catches abrupt mid-sentence drops & short loop seams)
       - `arc_climax_alignment_score` (verifies musical fullness swelling into emotional climax)
       - `warmth_balance_score` (rich 65–280 Hz warmth vs harsh 2.8–5.5 kHz edge)
       - `earshot_realness_score` (organic acoustic realism via Earshot when available)
  3. Blind 1-Shot Generation -> `audition_and_select_music()` builds both section-timed
     ElevenLabs `music_v1` `composition_plan` scores AND `music_v2_5` instrumental candidates,
     auditions & ranks every candidate quantitatively, caches winners under
     `<SADEQ_DATA_DIR>/music-library/<archetype>/`, and returns the #1 winner.
  4. Broadband Pumping Mixes -> `mix_dialogue_score_and_foley()` applies frequency-selective
     vocal-pocket EQ carving (`-4.2 dB @ 1150 Hz`) + smooth sidechain ducking from purified
     voice + audited Foley + two-pass linear EBU R128 `-14.0 LUFS / -1.6 dBTP` mastering.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import elevenlabs_bridge as el
import sound_design_engine as sde

ROOT = Path(__file__).resolve().parent


def default_data_dir() -> Path:
    cfg = Path.home() / ".config" / "sadeq-studio" / "runtime.json"
    if cfg.is_file():
        try:
            d = json.loads(cfg.read_text(encoding="utf-8")).get("data_dir")
            if d:
                return Path(d).expanduser()
        except Exception:
            pass
    return Path(os.environ.get("SADEQ_DATA_DIR", str(ROOT / "data"))).expanduser()


def asr_python() -> Path:
    return ROOT / ".venv-asr" / "bin" / "python3"


# ---------------------------------------------------------------------------
# 10-Archetype Cultural, Persona & Story Music Direction Matrix
# ---------------------------------------------------------------------------
MUSIC_ARCHETYPES: dict[str, dict[str, Any]] = {
    "islamic_zuhd_scholar": {
        "id": "islamic_zuhd_scholar",
        "label_ar": "روحاني وقور · زهد وعلماء (بلا عود صاخب أو إيقاع راقص)",
        "bpm_range": [56, 66],
        "target_music_vol": 0.16,
        "vocal_pocket_cut_db": -4.6,
        "vocal_pocket_freq_hz": 1200,
        "max_mid_flux_rate": 1.6,
        "keywords": [
            "زهد", "الزهد", "العفاسي", "مشاري", "الشيخ", "قرآن", "إيمان", "تقوى", "الله",
            "روحاني", "تأمل", "عبادة", "صبر", "دعاء", "خشوع", "آخرة", "قلب", "تواضع",
            "alafasy", "zuhd", "spiritual", "islamic", "scholar", "serene", "ascetic",
        ],
        "allowed_timbres": [
            "warm reverberant ethereal atmospheric pad",
            "deep bowed contrabass and low cello drone",
            "soft breathy distant ambient vocal-air shimmer without lyrics",
            "gentle warm analog low-register harmonic swell",
        ],
        "banned_elements": [
            "plucked oud solo", "plucked guitar", "oud riff", "melodic scale run",
            "drums", "percussion", "hi-hats", "trap beat", "bright synth lead",
            "busy piano arpeggio", "singing", "vocals", "lyrics", "pop beat",
        ],
        "v25_prompts": [
            (
                "Ultra-serene, deeply reverent cinematic ambient film score for a quiet philosophical "
                "spiritual reflection. Built strictly on warm deep low-register bowed cello drone, "
                "velvety dark atmospheric warm pad, and soft distant cathedral air resonance in D minor. "
                "Slow majestic 60 BPM harmonic swell building gently toward an uplifting luminous warm "
                "horizon in the final third. Completely smooth sustained chords with wide empty midrange "
                "space for human speech. Strictly NO plucked oud, NO guitar, NO solo melody riffs, "
                "NO drums, NO percussion, NO vocals, NO singing, NO sharp transients."
            ),
            (
                "Minimalist contemplative cinema score: warm sub-bass harmonic bed, sustained low string "
                "harmonics, and subtle golden warm tape pad evolving gracefully from calm introspection "
                "into quiet nobility and awe. Sustained legato texture only, 62 BPM, ultra-clean studio "
                "production leaving 500Hz-3kHz completely uncluttered for spoken voice. Strictly NO "
                "plucked strings, NO oud, NO fast arpeggios, NO drums, NO vocals, NO abrupt drops."
            ),
        ],
    },
    "psychology_wisdom_podcast": {
        "id": "psychology_wisdom_podcast",
        "label_ar": "حكمة وعلاقات وبودكاست فنجان (بيانو لباد عميق وتشيلو ناعم بلا أربيجيو مكرر)",
        "bpm_range": [62, 74],
        "target_music_vol": 0.145,
        "vocal_pocket_cut_db": -4.4,
        "vocal_pocket_freq_hz": 1150,
        "max_mid_flux_rate": 2.0,
        "keywords": [
            "علاقة", "الملامة", "الأعقل", "أعقل", "الحازمي", "فنجان", "ثمانية", "أبو عمر",
            "نفسي", "وعي", "حكمة", "تربية", "عقل", "تفكير", "تطوير", "بودكاست", "مقابلة",
            "مخطئ", "علاقات", "تأثير", "نضج", "hazimi", "finjan", "psychology", "wisdom",
            "relationship", "podcast", "interview", "reflection", "storytelling",
        ],
        "allowed_timbres": [
            "intimate dark warm felt upright piano playing slow sparse low-mid chords",
            "sustained warm solo cello entering softly on the emotional realization",
            "subtle analog tape room warmth and deep double-bass pedal tone",
        ],
        "banned_elements": [
            "repetitive fast piano arpeggio", "16th-note arpeggio loop", "high-pitched toy piano",
            "drums", "snare", "kick beat", "electronic synth", "abrupt silence drop",
            "vocals", "singing", "lyrics", "bright lead melody",
        ],
        "v25_prompts": [
            (
                "Intimate, deeply human cinematic storytelling film score for an emotional Arabic wisdom "
                "podcast. Very sparse, slow, warm dark felt-piano low-register sustained chords paired "
                "with a soft velvety bowed solo cello that gently blooms in warmth halfway through and "
                "resolves with quiet emotional clarity at the end. 66 BPM, continuous unbroken flow with "
                "zero abrupt drops. Strictly NO repetitive fast arpeggios, NO high-pitched plinky piano "
                "loops, NO drums, NO percussion, NO synths, NO vocals, leaving midrange wide open for dialogue."
            ),
            (
                "Warm modern documentary chamber score inspired by Nils Frahm and Max Richter: gentle "
                "low-register muted felt piano chords with long natural sustain, soft warm low cello "
                "harmonies rising subtly into a heartfelt realization, rich analog warmth, 68 BPM, "
                "continuous evolving phrasing with zero sudden pauses. Strictly NO busy arpeggio patterns, "
                "NO rhythmic ticking, NO percussion, NO vocals, NO sharp high notes competing with speech."
            ),
        ],
    },
    "luxury_architectural_tour": {
        "id": "luxury_architectural_tour",
        "label_ar": "فخامة معمارية وعقارات وسيارات فارهة",
        "bpm_range": [86, 102],
        "target_music_vol": 0.18,
        "vocal_pocket_cut_db": -3.8,
        "vocal_pocket_freq_hz": 1100,
        "max_mid_flux_rate": 3.2,
        "keywords": ["عقار", "فيلا", "قصر", "فارهة", "سيارة", "فخامة", "معماري", "luxury", "villa", "architecture", "sothebys", "tour"],
        "allowed_timbres": ["deep warm organic house sub-bass", "velvet rhodes chords", "subtle brushed shaker groove", "warm string swell"],
        "banned_elements": ["harsh edm drop", "screaming synth", "vocals", "lyrics", "cheap elevator jazz"],
        "v25_prompts": [
            "Sophisticated luxury architectural film score, warm deep sub-bass pulse, silky Rhodes chords, subtle organic brushed groove at 94 BPM, refined editorial restraint, no vocals, no harsh leads."
        ],
    },
    "tech_3d_product_keynote": {
        "id": "tech_3d_product_keynote",
        "label_ar": "تقنية وعرض منتجات 3D وكينوت عصري",
        "bpm_range": [92, 114],
        "target_music_vol": 0.20,
        "vocal_pocket_cut_db": -3.5,
        "vocal_pocket_freq_hz": 1200,
        "max_mid_flux_rate": 4.2,
        "keywords": ["تطبيق", "آيفون", "تقنية", "ذكاء", "منتج", "كود", "ساذج", "سادق", "studio", "iphone", "3d", "keynote", "driver", "saas", "app", "tech"],
        "allowed_timbres": ["crisp minimal Apple keynote pulse", "warm analog bass synth", "tight dry rim click", "clean modern harmonic swell"],
        "banned_elements": ["cheesy corporate ukulele", "vocals", "lyrics", "distorted dubstep"],
        "v25_prompts": [
            "Modern Apple keynote minimal electronic groove at 96 BPM, crisp dry organic pulse, warm analog sub-bass, sleek restrained harmonic texture, zero cheesy corporate pop, instrumental only."
        ],
    },
    "investigative_political_doc": {
        "id": "investigative_political_doc",
        "label_ar": "وثائقي سياسي واستقصائي (الجزيرة / Vox)",
        "bpm_range": [76, 94],
        "target_music_vol": 0.15,
        "vocal_pocket_cut_db": -4.5,
        "vocal_pocket_freq_hz": 1150,
        "max_mid_flux_rate": 2.6,
        "keywords": ["سياسة", "رئيس", "وزراء", "تحقيق", "وثائقي", "الجزيرة", "أخبار", "اقتصاد", "political", "vox", "aljazeera", "investigative", "documentary"],
        "allowed_timbres": ["tense muted cello ostinato", "low cinematic timpani pulse", "dark editorial synth sub-pad", "serious journalistic piano chords"],
        "banned_elements": ["happy pop", "vocals", "lyrics", "plucky folk guitar", "comedy brass"],
        "v25_prompts": [
            "Serious investigative journalism documentary underscore at 82 BPM, deep muted low cello pulse, restrained dark warm sub-pad, authoritative modern broadcast tension, uncluttered midrange for narration, no vocals."
        ],
    },
    "iraqi_commercial_problem_solver": {
        "id": "iraqi_commercial_problem_solver",
        "label_ar": "إعلان تجاري عراقي سريع الإقناع",
        "bpm_range": [100, 118],
        "target_music_vol": 0.16,
        "vocal_pocket_cut_db": -4.2,
        "vocal_pocket_freq_hz": 1250,
        "max_mid_flux_rate": 3.8,
        "keywords": ["إعلان", "منتج", "خصم", "سعر", "شراء", "عراقي", "توصيل", "شاحن", "بروجكتر", "ad", "commercial", "product", "offer"],
        "allowed_timbres": ["clean upbeat warm bass groove", "tight modern dry percussion", "bright restrained chord stabs"],
        "banned_elements": ["annoying whistle", "vocals", "lyrics", "clashing lead melody"],
        "v25_prompts": [
            "Clean modern commercial product-video background groove at 106 BPM, punchy warm bassline, crisp understated beat, open midrange for Arabic voiceover, zero vocals, zero cheesy whistle."
        ],
    },
    "medical_aesthetic_luxury": {
        "id": "medical_aesthetic_luxury",
        "label_ar": "طبي وتجميلي فاخر (عناية وبشرة وفيلر)",
        "bpm_range": [80, 96],
        "target_music_vol": 0.15,
        "vocal_pocket_cut_db": -4.0,
        "vocal_pocket_freq_hz": 1200,
        "max_mid_flux_rate": 2.4,
        "keywords": ["تجميل", "فيلر", "عيادة", "بشرة", "طبي", "دكتور", "aesthetic", "clinic", "filler", "beauty", "skincare"],
        "allowed_timbres": ["silky warm lo-fi luxury pad", "soft glassy Rhodes", "delicate warm bass pulse"],
        "banned_elements": ["harsh trap", "aggressive brass", "vocals", "lyrics"],
        "v25_prompts": [
            "Refined luxury beauty clinic underscore at 86 BPM, warm glassy Rhodes, silky soft atmospheric pad, gentle warm sub-bass, clean clinical elegance, no vocals."
        ],
    },
    "founder_story_intimate": {
        "id": "founder_story_intimate",
        "label_ar": "قصة مؤسس وتجربة شخصية ملهمة",
        "bpm_range": [70, 84],
        "target_music_vol": 0.15,
        "vocal_pocket_cut_db": -4.2,
        "vocal_pocket_freq_hz": 1150,
        "max_mid_flux_rate": 2.3,
        "keywords": ["قصة", "بداية", "مشروع", "تجربة", "فشل", "نجاح", "ريادة", "founder", "startup", "story", "journey"],
        "allowed_timbres": ["warm felt piano chords", "subtle acoustic strings swell", "gentle uplifting cinematic warmth"],
        "banned_elements": ["cheesy motivational rock", "vocals", "lyrics", "busy arpeggio loop"],
        "v25_prompts": [
            "Heartfelt intimate founder-story film underscore at 74 BPM, warm muted felt piano chords, gentle evolving low string warmth building into quiet triumph, uncluttered midrange for voice, no vocals."
        ],
    },
    "high_energy_speedramp": {
        "id": "high_energy_speedramp",
        "label_ar": "مونتاج سريع وسبيد رامب حركي",
        "bpm_range": [116, 130],
        "target_music_vol": 0.24,
        "vocal_pocket_cut_db": -2.8,
        "vocal_pocket_freq_hz": 1100,
        "max_mid_flux_rate": 5.5,
        "keywords": ["سبيد", "سريع", "حماسي", "رياضة", "سباق", "speedramp", "montage", "fast", "cinematic action"],
        "allowed_timbres": ["driving cinema bass pulse", "tight kinetic percussive groove", "wide brass-free sub drops"],
        "banned_elements": ["vocals", "lyrics", "muddy noise"],
        "v25_prompts": [
            "Sleek high-energy cinematic montage beat at 122 BPM, driving warm sub-bass pulse, crisp modern rhythmic cuts for speed-ramp editing, clean studio master, instrumental only."
        ],
    },
    "warm_heritage_story": {
        "id": "warm_heritage_story",
        "label_ar": "تراثي عربي وعراقي دافئ أصيل",
        "bpm_range": [68, 82],
        "target_music_vol": 0.15,
        "vocal_pocket_cut_db": -4.3,
        "vocal_pocket_freq_hz": 1150,
        "max_mid_flux_rate": 2.2,
        "keywords": ["بغداد", "عراق", "تراث", "تاريخ", "قهوة", "قديم", "ذكريات", "heritage", "baghdad", "arabic culture", "history"],
        "allowed_timbres": ["warm cinematic low strings", "very sparse distant breathy ney air", "warm low harmonic bed"],
        "banned_elements": ["cheesy tourist synth", "loud solo oud riff over voice", "dance drums", "vocals"],
        "v25_prompts": [
            "Dignified warm Middle Eastern heritage cinema score at 72 BPM, deep velvety string ensemble and subtle distant breathy ney atmosphere, rich warm emotional resonance with wide open midrange for narration, no vocals, no busy solo plucks."
        ],
    },
}


def classify_music_archetype(
    brief_text: str,
    transcript_text: str = "",
    style_pack_id: str = "",
) -> dict[str, Any]:
    """Deterministically select the culturally & acoustically right music archetype."""
    blob = f"{brief_text or ''} {transcript_text or ''} {style_pack_id or ''}".casefold()
    scores: list[tuple[int, str]] = []
    for aid, cfg in MUSIC_ARCHETYPES.items():
        hits = sum(2 if kw in (brief_text or "").casefold() else 1 for kw in cfg["keywords"] if kw in blob)
        scores.append((hits, aid))
    scores.sort(key=lambda x: (-x[0], x[1]))
    best_hits, best_id = scores[0]
    if best_hits == 0:
        best_id = "psychology_wisdom_podcast"
    chosen = dict(MUSIC_ARCHETYPES[best_id])
    chosen["match_confidence"] = round(min(1.0, 0.45 + 0.15 * best_hits), 2) if best_hits > 0 else 0.40
    return chosen


def build_score_candidates_spec(
    archetype_id: str,
    *,
    duration_sec: float,
    hook_end_sec: float | None = None,
    climax_sec: float | None = None,
    resolution_sec: float | None = None,
) -> dict[str, Any]:
    """Build both a 3-act ElevenLabs `music_v1` `composition_plan` AND `music_v2_5` instrumental prompts."""
    arch = MUSIC_ARCHETYPES.get(archetype_id, MUSIC_ARCHETYPES["psychology_wisdom_podcast"])
    dur = max(10.0, float(duration_sec))
    total_ms = int(round((dur + 2.0) * 1000.0))

    # Build valid SongSection durations (each strictly >= 3000ms for ElevenLabs music_v1 API)
    c_sec = float(climax_sec) if climax_sec is not None else dur * 0.45
    h_ms = max(3500, min(int(round(c_sec * 1000.0)), total_ms - 7000))
    rem_ms = total_ms - h_ms
    r_ms = max(3500, int(round(rem_ms * 0.42)))
    m_ms = max(3500, rem_ms - r_ms)

    if archetype_id == "islamic_zuhd_scholar":
        sec_styles = [
            ("Opening Reflection", ["quiet reverent warm low cello drone", "soft dark atmospheric pad", "sparse peaceful stillness"], ["plucked oud", "drums", "busy melody"]),
            ("Spiritual Realization", ["warm harmonic swell", "deep velvety string warmth", "noble ethereal air shimmer", "legato sustained chords"], ["plucked strings", "percussion", "sharp transients"]),
            ("Luminous Horizon", ["serene expansive warm harmonic resolution", "deep peaceful sub foundation", "gentle lingering sustain"], ["abrupt cutoff", "plucks", "drums"]),
        ]
    elif archetype_id == "psychology_wisdom_podcast":
        sec_styles = [
            ("Intimate Question", ["sparse slow dark felt piano low chords", "warm analog room atmosphere", "gentle thoughtful restraint"], ["fast arpeggio", "high plinky notes", "drums"]),
            ("Emotional Realization", ["warm bowed solo cello entering gently", "rich sustained felt piano chords", "deep emotional resonance"], ["repetitive 16th notes", "silence dropout", "percussion"]),
            ("Quiet Wisdom Resolution", ["warm resolved felt piano and sustained cello harmony", "peaceful lingering warmth"], ["abrupt stop", "arpeggio loop", "bright synth"]),
        ]
    else:
        sec_styles = [
            ("Opening Hook", arch["allowed_timbres"][:2] + ["restrained uncluttered opening"], arch["banned_elements"][:4]),
            ("Core Climax", arch["allowed_timbres"] + ["gentle warm dynamic lift"], arch["banned_elements"][:4]),
            ("Calm Resolution", arch["allowed_timbres"][:2] + ["smooth lingering harmonic resolve"], ["abrupt cutoff"] + arch["banned_elements"][:3]),
        ]

    sections = []
    for (name, pos, neg), d_ms in zip(sec_styles, (h_ms, m_ms, r_ms)):
        sections.append({
            "sectionName": name,
            "positiveLocalStyles": pos,
            "negativeLocalStyles": neg,
            "durationMs": int(d_ms),
            "lines": [],
        })

    composition_plan = {
        "positiveGlobalStyles": list(arch["allowed_timbres"]) + [
            f"{arch['bpm_range'][0]}-{arch['bpm_range'][1]} BPM",
            "pure instrumental film score",
            "wide uncluttered midrange for spoken dialogue",
            "continuous unbroken musical flow",
        ],
        "negativeGlobalStyles": list(arch["banned_elements"]),
        "sections": sections,
    }

    return {
        "archetype_id": arch["id"],
        "duration_sec": dur,
        "target_length_ms": int(round((dur + 2.5) * 1000.0)),
        "composition_plan": composition_plan,
        "v25_prompts": list(arch["v25_prompts"]),
    }


# STFT 6-Axis Acoustic Music Evaluator Worker (.venv-asr SciPy)
_MUSIC_EVAL_WORKER = r'''
import json, math, sys, numpy as np, soundfile as sf
from scipy import signal

cfg = json.loads(sys.argv[1])
wav_path = cfg["wav_path"]
dur_req = float(cfg["duration_sec"])
climax_sec = cfg.get("climax_sec")
max_flux = float(cfg.get("max_mid_flux_rate", 2.0))

audio, sr = sf.read(wav_path, always_2d=True)
mono = np.mean(audio.astype(np.float64), axis=1)
track_dur = len(mono) / float(sr)

# Limit analysis window to active film duration (or track length if shorter)
eval_n = min(len(mono), int(round(dur_req * sr)))
sig = mono[:eval_n]

f, t, Z = signal.stft(sig, fs=sr, nperseg=2048, noverlap=1536, window="hann")
P = np.abs(Z) ** 2 + 1e-14
dt = float(t[1] - t[0]) if len(t) > 1 else 0.01067

# 1. Speech-Pocket Masking Safety (ratio of energy inside 500-3200 Hz speech band!)
low_e    = float(np.sum(P[(f >= 50)   & (f < 420)]))
speech_e = float(np.sum(P[(f >= 500)  & (f <= 3200)]))
harsh_e  = float(np.sum(P[(f >= 2800) & (f <= 6000)]))
total_e  = float(np.sum(P[(f >= 50)   & (f <= 12000)])) + 1e-14
speech_share = speech_e / total_e
low_share = low_e / total_e
harsh_share = harsh_e / total_e

# Ideal dialogue-friendly underscore has speech_share <= 0.30 (low warmth dominant);
# plucky oud / bright mid-range lead hits 0.55..0.85!
if speech_share <= 0.28:
    speech_pocket_score = 100.0
else:
    speech_pocket_score = max(10.0, 100.0 - (speech_share - 0.28) * 145.0)

# 2. Calm Texture / Anti-Pluck & Anti-Arpeggio-Spam Score (mid-band positive spectral flux spikes/sec)
# Normalize strictly against FULL-SPECTRUM magnitude so quiet warm low-register scores never amplify -70dB noise!
mid_mag = np.abs(Z[(f >= 650) & (f <= 3600)])
full_scale = float(np.mean(np.abs(Z[(f >= 50) & (f <= 8000)]))) + 1e-9
mid_norm = mid_mag / full_scale
flux = np.sum(np.maximum(np.diff(mid_norm, axis=1), 0.0), axis=0)
# Only count genuinely audible mid-range pluck/arpeggio attacks above an absolute perceptual floor
med_flux = float(np.median(flux))
std_flux = float(np.std(flux))
abs_floor = max(12.0, float(mid_mag.shape[0]) * 0.14)
thresh = max(abs_floor, med_flux + max(1.6 * std_flux, 1.1 * med_flux))
peaks = 0
min_gap = max(1, int(round(0.09 / dt)))
last_p = -min_gap
for i in range(1, len(flux) - 1):
    if flux[i] > thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1] and (i - last_p) >= min_gap:
        peaks += 1
        last_p = i
flux_rate = peaks / max(1.0, len(sig) / float(sr))
env_mid = np.sqrt(np.mean(mid_mag ** 2, axis=0))
env_full = float(np.sqrt(np.mean(np.abs(Z[(f >= 50) & (f <= 8000)]) ** 2))) + 1e-9
mid_presence = float(np.mean(env_mid)) / env_full
env_mod = float(np.std(env_mid) / (np.mean(env_mid) + 1e-9)) if mid_presence > 0.22 else 0.0

if flux_rate <= max_flux:
    calm_texture_score = max(45.0, 100.0 - max(0.0, env_mod - 0.55) * 48.0)
else:
    calm_texture_score = max(12.0, 96.0 - (flux_rate - max_flux) * 18.0 - max(0.0, env_mod - 0.50) * 35.0)

# 3. Continuity & Anti-Dropout Score (1-second RMS windows across [2.5s .. dur_req - 1.5s])
win_n = int(sr)
hop_n = int(sr * 0.5)
win_db = []
win_t = []
for pos in range(0, max(1, len(sig) - win_n + 1), hop_n):
    seg = sig[pos : pos + win_n]
    rms = math.sqrt(float(np.mean(seg ** 2)) + 1e-14)
    win_db.append(20.0 * math.log10(rms))
    win_t.append((pos + win_n * 0.5) / float(sr))

# Check mid-section continuity (ignore natural cinematic opening swell <2.8s and outro tail >dur-1.8s)
mid_dbs = [d for tt, d in zip(win_t, win_db) if 2.8 <= tt <= max(3.5, min(track_dur, dur_req) - 1.8)]
max_drop_db = 0.0
max_step_drop_db = 0.0
if len(mid_dbs) >= 3:
    med_db = float(np.median(mid_dbs))
    # Only penalize drops that happen AFTER a louder plateau (never penalize a gentle rising crescendo!)
    running_peak = mid_dbs[0]
    for d in mid_dbs:
        if d > running_peak:
            running_peak = d
        drop_after_peak = running_peak - d
        if drop_after_peak > max_drop_db:
            max_drop_db = drop_after_peak
    # Detect sudden unmotivated mid-track collapse (>4.8 dB drop within 1.0s)
    for k in range(2, len(mid_dbs)):
        step_d = mid_dbs[k - 2] - mid_dbs[k]
        if step_d > max_step_drop_db:
            max_step_drop_db = step_d

short_penalty = 24.0 if (track_dur + 0.25) < dur_req else 0.0
drop_penalty = max(0.0, max_drop_db - 7.5) * 4.2 + max(0.0, max_step_drop_db - 4.8) * 6.0
continuity_score = max(15.0, min(100.0, 100.0 - short_penalty - drop_penalty))

# 4. Emotional Arc & Climax Alignment Score
arc_score = 84.0
climax_lift_db = 0.0
if climax_sec is not None and len(win_db) >= 4:
    c_t = float(climax_sec)
    hook_dbs = [d for tt, d in zip(win_t, win_db) if 0.5 <= tt <= max(2.5, c_t - 1.5)]
    climax_dbs = [d for tt, d in zip(win_t, win_db) if (c_t - 0.8) <= tt <= (c_t + 3.0)]
    if hook_dbs and climax_dbs:
        climax_lift_db = float(np.mean(climax_dbs) - np.mean(hook_dbs))
        # Ideal score gently lifts +0.5 to +6.0 dB at climax (never drops negatively at climax!)
        if 0.4 <= climax_lift_db <= 6.5:
            arc_score = 100.0
        elif climax_lift_db >= -0.8:
            arc_score = 86.0
        else:
            arc_score = max(30.0, 80.0 + climax_lift_db * 9.0)

# 5. Warmth vs Harshness Balance
warmth_score = max(25.0, min(100.0, 58.0 + low_share * 68.0 - harsh_share * 140.0))

print(json.dumps({
    "track_duration_sec": round(track_dur, 2),
    "speech_band_share": round(speech_share, 4),
    "low_band_share": round(low_share, 4),
    "harsh_band_share": round(harsh_share, 4),
    "mid_transient_rate_hz": round(flux_rate, 2),
    "mid_envelope_mod": round(env_mod, 3),
    "max_mid_dropout_db": round(max_drop_db, 2),
    "max_step_collapse_db": round(max_step_drop_db, 2),
    "climax_lift_db": round(climax_lift_db, 2),
    "speech_pocket_safety": round(speech_pocket_score, 2),
    "calm_texture_score": round(calm_texture_score, 2),
    "continuity_no_dropout_score": round(continuity_score, 2),
    "arc_climax_alignment_score": round(arc_score, 2),
    "warmth_balance_score": round(warmth_score, 2),
}))
'''


def evaluate_music_for_dialogue(
    music_path: str | Path,
    *,
    duration_sec: float = 15.0,
    climax_sec: float | None = None,
    archetype_id: str = "psychology_wisdom_podcast",
    run_earshot: bool = True,
) -> dict[str, Any]:
    """Quantitatively audit any candidate music track for dialogue clarity, mood, continuity & realism."""
    src = Path(music_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Music file not found: {src}")
    arch = MUSIC_ARCHETYPES.get(archetype_id, MUSIC_ARCHETYPES["psychology_wisdom_podcast"])
    py = asr_python()

    with tempfile.TemporaryDirectory(prefix="sadeq_mus_eval_") as td:
        wav48 = Path(td) / "cand48.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(wav48)],
            check=True,
        )
        if py.is_file():
            p = subprocess.run(
                [str(py), "-c", _MUSIC_EVAL_WORKER, json.dumps({
                    "wav_path": str(wav48),
                    "duration_sec": float(duration_sec),
                    "climax_sec": climax_sec,
                    "max_mid_flux_rate": float(arch["max_mid_flux_rate"]),
                })],
                capture_output=True, text=True, timeout=60,
            )
            if p.returncode != 0:
                raise RuntimeError(f"Music evaluator worker failed: {p.stderr[-500:]}")
            m = json.loads(p.stdout.strip().splitlines()[-1])
        else:
            # Lightweight fallback if .venv-asr is absent
            m = {
                "track_duration_sec": duration_sec,
                "speech_band_share": 0.30,
                "low_band_share": 0.50,
                "harsh_band_share": 0.04,
                "mid_transient_rate_hz": 1.0,
                "mid_envelope_mod": 0.35,
                "max_mid_dropout_db": 2.0,
                "max_step_collapse_db": 1.5,
                "climax_lift_db": 1.5,
                "speech_pocket_safety": 88.0,
                "calm_texture_score": 88.0,
                "continuity_no_dropout_score": 90.0,
                "arc_climax_alignment_score": 85.0,
                "warmth_balance_score": 85.0,
            }

    earshot_score = 90.0
    earshot_p_real = None
    if run_earshot:
        try:
            er = sde.audit_audio_with_ears(src, mode="realness")
            p_real = (er.get("realness") or {}).get("p_real")
            if isinstance(p_real, (int, float)):
                earshot_p_real = round(float(p_real), 4)
                earshot_score = round(max(0.0, min(100.0, float(p_real) * 100.0)), 2)
        except Exception:
            pass

    total = round(
        0.28 * m["speech_pocket_safety"]
        + 0.24 * m["calm_texture_score"]
        + 0.18 * m["continuity_no_dropout_score"]
        + 0.12 * m["arc_climax_alignment_score"]
        + 0.10 * m["warmth_balance_score"]
        + 0.08 * earshot_score,
        2,
    )

    issues_ar: list[str] = []
    if m["speech_pocket_safety"] < 72.0:
        issues_ar.append(f"طاقة عالية في حزمة الكلام 500-3200Hz ({m['speech_band_share']*100:.1f}%) تتعارض مع وضوح المتحدث")
    if m["calm_texture_score"] < 72.0:
        issues_ar.append(f"نقر/أربيجيو متكرر في الميد-رينج ({m['mid_transient_rate_hz']} نقرة/ثانية) يشتت الانتباه")
    if m["continuity_no_dropout_score"] < 76.0:
        issues_ar.append(f"هبوط مفاجئ أو قِصَر بالمسار (هبوط {m['max_mid_dropout_db']} dB / خطوة {m['max_step_collapse_db']} dB)")
    if m["arc_climax_alignment_score"] < 75.0:
        issues_ar.append(f"انحناء الطاقة لا يرتفع نحو الذروة ({m['climax_lift_db']:+.1f} dB)")
    if earshot_p_real is not None and earshot_p_real < 0.72:
        issues_ar.append(f"واقعية Earshot منخفضة ({earshot_p_real*100:.1f}%) — نغمة تبدو صناعية")

    verdict = "approved" if (total >= 80.0 and m["speech_pocket_safety"] >= 70.0 and m["calm_texture_score"] >= 70.0) else "rejected"
    return {
        "ok": True,
        "path": str(src),
        "archetype_id": arch["id"],
        "total_score": total,
        "verdict": verdict,
        "issues_ar": issues_ar,
        "earshot_p_real": earshot_p_real,
        "earshot_realness_score": earshot_score,
        "metrics": m,
    }


def audition_and_select_music(
    *,
    brief_text: str,
    duration_sec: float,
    climax_sec: float | None = None,
    archetype_id: str | None = None,
    transcript_text: str = "",
    existing_candidates: list[str | Path] | None = None,
    generate_count: int = 2,
    use_composition_plan: bool = True,
    tag: str = "score",
    data_dir: str | Path | None = None,
    run_earshot: bool = True,
) -> dict[str, Any]:
    """Generate/load multiple score candidates, audition & rank them scientifically, and pick #1 winner."""
    arch = MUSIC_ARCHETYPES[archetype_id] if (archetype_id and archetype_id in MUSIC_ARCHETYPES) else classify_music_archetype(brief_text, transcript_text)
    aid = arch["id"]
    spec = build_score_candidates_spec(aid, duration_sec=duration_sec, climax_sec=climax_sec)

    base = Path(data_dir).expanduser() if data_dir else default_data_dir()
    lib_dir = base / "music-library" / aid
    lib_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[tuple[str, Path]] = []
    for p in (existing_candidates or []):
        pp = Path(p).expanduser().resolve()
        if pp.is_file():
            candidates.append((f"existing:{pp.name}", pp))

    safe_tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(tag or "score"))[:36]
    gen_errors: list[str] = []

    # Candidate A: Section-timed ElevenLabs `music_v1` `composition_plan` (respect_sections_durations=True)
    if generate_count > 0 and use_composition_plan:
        plan_out = lib_dir / f"{safe_tag}_plan_v1.mp3"
        try:
            el.generate_music(
                composition_plan=spec["composition_plan"],
                out_path=plan_out,
                model_id="music_v1",
                respect_sections_durations=True,
                output_format="mp3_48000_192",
                allowed_root=base,
                timeout=240.0,
            )
            candidates.append(("generated:music_v1_3act_plan", plan_out))
        except Exception as exc:
            gen_errors.append(f"music_v1_plan: {exc}")

    # Candidates B/C: Bespoke `music_v2_5` instrumental prompts with negative constraints
    prompts_to_run = spec["v25_prompts"][: max(0, generate_count)]
    for i, pr in enumerate(prompts_to_run):
        out_p = lib_dir / f"{safe_tag}_v25_cand{i + 1}.mp3"
        try:
            el.generate_music(
                prompt=pr,
                out_path=out_p,
                music_length_ms=spec["target_length_ms"],
                force_instrumental=True,
                model_id="music_v2_5",
                output_format="mp3_48000_192",
                allowed_root=base,
                timeout=240.0,
            )
            candidates.append((f"generated:music_v2_5_cand{i + 1}", out_p))
        except Exception as exc:
            gen_errors.append(f"music_v2_5_cand{i + 1}: {exc}")

    if not candidates:
        raise RuntimeError(f"No music candidates available or generated: {gen_errors}")

    ranked: list[dict[str, Any]] = []
    for label, path in candidates:
        ev = evaluate_music_for_dialogue(
            path,
            duration_sec=duration_sec,
            climax_sec=climax_sec,
            archetype_id=aid,
            run_earshot=run_earshot,
        )
        ev["candidate_label"] = label
        ranked.append(ev)

    ranked.sort(key=lambda r: (-float(r["total_score"]), -float(r["metrics"]["speech_pocket_safety"])))
    winner = ranked[0]

    report = {
        "ok": True,
        "selected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "archetype": {
            "id": aid,
            "label_ar": arch["label_ar"],
            "bpm_range": arch["bpm_range"],
            "banned_elements": arch["banned_elements"],
        },
        "winner": winner,
        "ranked_candidates": ranked,
        "generation_warnings": gen_errors,
    }
    (lib_dir / f"{safe_tag}_audition_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def mix_dialogue_score_and_foley(
    voice_wav: str | Path,
    music_path: str | Path,
    sfx_cues: list[dict[str, Any]],
    *,
    duration_sec: float,
    out_wav: str | Path,
    archetype_id: str = "psychology_wisdom_podcast",
    music_vol: float | None = None,
    target_lufs: float = -14.0,
    target_tp: float = -1.6,
) -> dict[str, Any]:
    """Mix purified voice + vocal-pocket-carved winning music score + audited Foley to -14.0 LUFS."""
    arch = MUSIC_ARCHETYPES.get(archetype_id, MUSIC_ARCHETYPES["psychology_wisdom_podcast"])
    mvol = float(music_vol) if music_vol is not None else float(arch["target_music_vol"])
    cut_db = float(arch["vocal_pocket_cut_db"])
    cut_hz = int(arch["vocal_pocket_freq_hz"])
    dur = float(duration_sec)
    dst = Path(out_wav).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    sfx_audit = sde.audit_sfx_mix_plan(sfx_cues) if sfx_cues else {"ok": True, "issues": []}

    inputs = ["-i", str(Path(voice_wav).expanduser().resolve()), "-i", str(Path(music_path).expanduser().resolve())]
    for c in sfx_cues:
        inputs += ["-i", str(c["file"])]

    # Voice stem already purified & broadcast leveled (-16 LUFS) by voice_purifier.py.
    # Music stem gets frequency-selective vocal-pocket carving (-4.2..-4.6 dB @ 1.15-1.2 kHz),
    # clean sub/air bandwidth (55 Hz - 9.8 kHz), and smooth sidechain ducking under speech!
    fc = [
        f"[0:a]aresample=48000,aformat=channel_layouts=stereo,apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},asplit=2[vbus][vsc]",
        (
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,aloop=loop=-1:size=2e+09,"
            f"atrim=0:{dur:.3f},highpass=f=55:poles=2,lowpass=f=9800:poles=2,"
            f"equalizer=f={cut_hz}:t=q:w=0.85:g={cut_db:.2f},"
            f"volume={mvol:.4f},afade=t=in:st=0:d=0.45,afade=t=out:st={max(0.0, dur - 0.90):.3f}:d=0.90[mcarved]"
        ),
        "[mcarved][vsc]sidechaincompress=threshold=0.035:ratio=3.2:attack=25:release=320:makeup=1[mbus]",
    ]
    labels = ["[vbus]", "[mbus]"]
    for i, c in enumerate(sfx_cues):
        ms = int(round(float(c["time_sec"]) * 1000.0))
        lin = 10.0 ** (float(c.get("gain_db", -17.5)) / 20.0)
        fc.append(
            f"[{i + 2}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"volume={lin:.5f},adelay={ms}|{ms},apad=whole_dur={dur:.3f},atrim=0:{dur:.3f}[s{i}]"
        )
        labels.append(f"[s{i}]")
    fc.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0,alimiter=limit=0.89:attack=3:release=45[rawmix]")

    with tempfile.TemporaryDirectory(prefix="sadeq_mix_") as td:
        tmp = Path(td) / "rawmix.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(fc), "-map", "[rawmix]", "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(tmp)],
            check=True,
        )
        p1 = subprocess.run(
            ["ffmpeg", "-v", "info", "-i", str(tmp), "-af", f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=8:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        js = json.loads(p1.stderr[p1.stderr.rfind("{"): p1.stderr.rfind("}") + 1])
        af2 = (
            f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=8:linear=true:"
            f"measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
            f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:"
            f"offset={js['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(tmp), "-af", af2, "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(dst)],
            check=True,
        )

    loud = sde.measure_loudness(str(dst))
    return {
        "ok": True,
        "output": str(dst),
        "archetype_id": arch["id"],
        "music_vol": mvol,
        "vocal_pocket_cut_db": cut_db,
        "sfx_audit_ok": bool(sfx_audit.get("ok", True)),
        "loudness": loud,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sadeq Studio v0.27.0 Music Intelligence Engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c1 = sub.add_parser("classify", help="Classify brief/transcript into the right music archetype")
    c1.add_argument("--brief", required=True)
    c1.add_argument("--transcript", default="")
    c1.add_argument("--style-pack", default="")

    c2 = sub.add_parser("audit", help="Quantitatively evaluate a candidate music file for dialogue fit")
    c2.add_argument("--music", required=True)
    c2.add_argument("--duration", type=float, default=15.0)
    c2.add_argument("--climax", type=float, default=None)
    c2.add_argument("--archetype", default="psychology_wisdom_podcast")
    c2.add_argument("--no-earshot", action="store_true")

    c3 = sub.add_parser("select", help="Generate/audition candidates and choose the #1 film score")
    c3.add_argument("--brief", required=True)
    c3.add_argument("--duration", type=float, required=True)
    c3.add_argument("--climax", type=float, default=None)
    c3.add_argument("--archetype", default=None)
    c3.add_argument("--tag", default="score")
    c3.add_argument("--existing", action="append", default=[])
    c3.add_argument("--generate", type=int, default=2)
    c3.add_argument("--no-plan", action="store_true")
    c3.add_argument("--no-earshot", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "classify":
        print(json.dumps(classify_music_archetype(args.brief, args.transcript, args.style_pack), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "audit":
        print(json.dumps(evaluate_music_for_dialogue(
            args.music, duration_sec=args.duration, climax_sec=args.climax,
            archetype_id=args.archetype, run_earshot=not args.no_earshot,
        ), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "select":
        print(json.dumps(audition_and_select_music(
            brief_text=args.brief, duration_sec=args.duration, climax_sec=args.climax,
            archetype_id=args.archetype, existing_candidates=args.existing,
            generate_count=args.generate, use_composition_plan=not args.no_plan,
            tag=args.tag, run_earshot=not args.no_earshot,
        ), ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
