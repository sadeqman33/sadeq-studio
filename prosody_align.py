"""Commercially safe Arabic/Iraqi CTC forced alignment, local prosody extraction, and visual anchor sampling.

Obeys Sadeq Studio AGENTS.md:
- Source media is strictly read-only.
- Cached alignment models are read strictly from <data_dir>/models/ (never fetched remotely during alignment).
- Only permissive commercial-safe CTC models are permitted (Apache-2.0 wav2vec2 + BSD-2-Clause ctc-forced-aligner);
  non-commercial models such as Meta MMS-300M-1130 / MMS_FA (CC-BY-NC-4.0) are explicitly rejected.
- Never fabricates speech or alters original Arabic display words for captions.
"""

from __future__ import annotations

import array
import copy
import json
import math
import os
import re
import shutil
import struct
import subprocess
import unicodedata
import wave
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover - exercised in system python3 without numpy
    np = None  # type: ignore

try:
    from numba import njit  # type: ignore
except ImportError:  # pragma: no cover
    njit = None  # type: ignore


# ---------------------------------------------------------------------------
# 1. Commercial-Safe Model Registry & License Guard
# ---------------------------------------------------------------------------

ARABIC_CTC_MODEL = 'jonatasgrosman/wav2vec2-large-xlsr-53-arabic'
ENGLISH_CTC_MODEL = 'facebook/wav2vec2-base-960h'

COMMERCIAL_SAFE_MODELS: dict[str, dict[str, Any]] = {
    ARABIC_CTC_MODEL: {
        'model_id': ARABIC_CTC_MODEL,
        'language': 'ar',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'architecture': 'wav2vec2-ctc',
        'frame_stride_ms': 20.0,
        'notice': 'jonatasgrosman/wav2vec2-large-xlsr-53-arabic (Apache-2.0)',
    },
    ENGLISH_CTC_MODEL: {
        'model_id': ENGLISH_CTC_MODEL,
        'language': 'en',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'architecture': 'wav2vec2-ctc',
        'frame_stride_ms': 20.0,
        'notice': 'facebook/wav2vec2-base-960h (Apache-2.0)',
    },
}

ALIGNER_DEPENDENCY_NOTICES: tuple[str, ...] = (
    'jonatasgrosman/wav2vec2-large-xlsr-53-arabic — Apache-2.0',
    'facebook/wav2vec2-base-960h — Apache-2.0',
    'ctc-forced-aligner — BSD-2-Clause',
)

PERMISSIVE_LICENSES: frozenset[str] = frozenset({
    'apache-2.0',
    'mit',
    'bsd-2-clause',
    'bsd-3-clause',
    'isc',
    'cc0-1.0',
})

_FORBIDDEN_NONCOMMERCIAL_SUBSTRINGS: tuple[str, ...] = (
    'mms-300m',
    'mms_300m',
    'mms-1b',
    'mms_1b',
    'mms_fa',
    'mms-fa',
    'mms-300m-1130',
    'facebook/mms',
    'mahmoudashraf/mms',
    'torchaudio.pipelines.mms',
    'cc-by-nc',
    'cc_by_nc',
    'non-commercial',
    'noncommercial',
)
_FORBIDDEN_MMS_WORD_RE = re.compile(r'(?:^|[/_\-\s.:])mms(?:$|[/_\-\s.:])', re.IGNORECASE)
_NC_LICENSE_RE = re.compile(r'(?:^|[^a-z])(?:cc[\-_ ]?by[\-_ ]?nc|nc|non[\-_ ]?commercial)(?:$|[^a-z])', re.IGNORECASE)


class CommercialLicenseError(ValueError):
    """Raised when a non-commercial or unapproved model/license is requested."""


def validate_commercial_model(model_id: str, license_hint: str | None = None) -> dict[str, Any]:
    """Verify model_id is in the commercial-safe registry and never a CC-BY-NC / MMS model."""
    if not isinstance(model_id, str) or not model_id.strip():
        raise CommercialLicenseError('Empty CTC alignment model_id is not allowed.')
    cleaned = model_id.strip()
    low = cleaned.lower()

    if license_hint is not None:
        hint = str(license_hint).strip().lower()
        if not hint or _NC_LICENSE_RE.search(hint) or hint not in PERMISSIVE_LICENSES:
            raise CommercialLicenseError(
                f'Rejected non-commercial or non-permissive license {license_hint!r} for model {cleaned!r}.'
            )

    for bad in _FORBIDDEN_NONCOMMERCIAL_SUBSTRINGS:
        if bad in low:
            raise CommercialLicenseError(
                f'Rejected non-commercial model {cleaned!r} (matched forbidden pattern {bad!r}; '
                f'CC-BY-NC / MMS models are banned in Sadeq Studio). '
                f'Use Apache-2.0 {ARABIC_CTC_MODEL!r} or {ENGLISH_CTC_MODEL!r}.'
            )
    if _FORBIDDEN_MMS_WORD_RE.search(low):
        raise CommercialLicenseError(
            f'Rejected non-commercial MMS model {cleaned!r}. '
            f'Use Apache-2.0 {ARABIC_CTC_MODEL!r} or {ENGLISH_CTC_MODEL!r}.'
        )

    spec = COMMERCIAL_SAFE_MODELS.get(cleaned)
    if spec is None or not spec.get('commercial_safe'):
        allowed = ', '.join(sorted(COMMERCIAL_SAFE_MODELS))
        raise CommercialLicenseError(
            f'Unapproved alignment model {cleaned!r}. Only vetted commercial-safe models are allowed: {allowed}'
        )
    return copy.deepcopy(spec)


def get_model_spec(language: str = 'ar', model_id: str | None = None) -> dict[str, Any]:
    """Return the vetted commercial-safe model spec for language or explicit model_id."""
    if model_id is not None:
        return validate_commercial_model(model_id)
    lang = (language or 'ar').strip().lower()
    if lang.startswith('en'):
        return validate_commercial_model(ENGLISH_CTC_MODEL)
    return validate_commercial_model(ARABIC_CTC_MODEL)


def list_commercial_models() -> list[dict[str, Any]]:
    """Return metadata for all commercial-safe CTC alignment models."""
    return [copy.deepcopy(v) for v in COMMERCIAL_SAFE_MODELS.values()]


def _has_model_weights(path: Path) -> bool:
    if not path.is_dir():
        return False
    if not (path / 'config.json').exists():
        return False
    return any(
        (path / name).exists()
        for name in ('model.safetensors', 'pytorch_model.bin', 'weights.safetensors')
    )


def resolve_local_model_dir(model_id: str, data_dir: str | Path | None) -> Path | None:
    """Locate a locally cached commercial-safe model strictly inside <data_dir>/models/."""
    spec = validate_commercial_model(model_id)
    if not data_dir:
        return None
    models_root = Path(data_dir).expanduser() / 'models'
    if not models_root.is_dir():
        return None

    mid = spec['model_id']
    slug_dash = mid.replace('/', '--')
    short_name = mid.split('/')[-1]
    candidates = [
        models_root / slug_dash,
        models_root / mid,
        models_root / short_name,
    ]
    hf_snapshots = models_root / f'models--{slug_dash}' / 'snapshots'
    if hf_snapshots.is_dir():
        for snap in sorted(hf_snapshots.iterdir(), reverse=True):
            candidates.append(snap)

    for cand in candidates:
        if _has_model_weights(cand):
            return cand
    return None


# ---------------------------------------------------------------------------
# 2. Iraqi Dialect Display-Safe Normalization & Clitic Preservation
# ---------------------------------------------------------------------------

_ARABIC_DIACRITICS_RE = re.compile(r'[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]')
_ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]')
_ARABIC_LETTER_RE = re.compile(r'[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]')
_LATIN_LETTER_RE = re.compile(r'[A-Za-z]')
_PUNCT_STRIP_RE = re.compile(r'[^\w\s\u0600-\u06ff]+')

# Display-safe alignment-only translation table for Arabic wav2vec2 vocabulary:
# - Unifies Alif variants: أ إ آ ٱ -> ا
# - Maps Iraqi / Persian colloquial letters to closest standard Arabic wav2vec2 phoneme/letter:
#   گ -> ق, چ -> ج, پ -> ب, ڤ -> ف, ژ -> ز, ک -> ك, ی -> ي
_CTC_ARABIC_TRANSLATE = str.maketrans({
    'أ': 'ا',
    'إ': 'ا',
    'آ': 'ا',
    'ٱ': 'ا',
    'گ': 'ق',
    'ݣ': 'ق',
    'ڭ': 'ق',
    'چ': 'ج',
    'پ': 'ب',
    'ڤ': 'ف',
    'ڥ': 'ف',
    'ژ': 'ز',
    'ک': 'ك',
    'ی': 'ي',
    'ە': 'ه',
})

# Attached Arabic clitic prefixes (never split during alignment or post-processing).
_ARABIC_CLITIC_PREFIXES: tuple[str, ...] = (
    'وبال', 'ولل', 'فبال', 'فلل', 'وال', 'بال', 'فال', 'كال', 'لل', 'ال', 'و', 'ب', 'ل',
)


def normalize_for_ctc_arabic(word: str) -> str:
    """Create an alignment-only Arabic normalization while leaving caller display strings untouched.

    - Strips tatweel (ـ), Harakat/diacritics, zero-width/BiDi controls, and punctuation.
    - Unifies Alif variants (أ إ آ ٱ -> ا).
    - Maps Iraqi/Persian colloquial letters (گ -> ق, چ -> ج, پ -> ب, ڤ -> ف, ک -> ك, ی -> ي).
    - Preserves Arabic clitics (و/ب/ل/ال) intact.
    """
    if not isinstance(word, str):
        word = '' if word is None else str(word)
    text = unicodedata.normalize('NFKC', word)
    text = _ZERO_WIDTH_RE.sub('', text)
    text = _ARABIC_DIACRITICS_RE.sub('', text)
    text = text.translate(_CTC_ARABIC_TRANSLATE)
    text = _PUNCT_STRIP_RE.sub(' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def normalize_for_ctc_english(word: str) -> str:
    """Create an alignment-only normalized form for Apache-2.0 wav2vec2-base-960h."""
    if not isinstance(word, str):
        word = '' if word is None else str(word)
    text = unicodedata.normalize('NFKC', word)
    text = _ZERO_WIDTH_RE.sub('', text)
    text = re.sub(r"[^A-Za-z'\s]+", ' ', text)
    return re.sub(r'\s+', ' ', text).strip().upper()


def has_arabic_clitic(word: str) -> bool:
    """Return True if an Arabic word carries a common attached clitic prefix (و/ب/ل/ال)."""
    norm = normalize_for_ctc_arabic(word)
    if not norm or ' ' in norm or not _ARABIC_LETTER_RE.search(norm):
        return False
    for prefix in _ARABIC_CLITIC_PREFIXES:
        if norm.startswith(prefix) and len(norm) >= len(prefix) + 2:
            return True
    return False


def prepare_alignment_words(words: Sequence[dict[str, Any]], language: str = 'ar') -> list[dict[str, Any]]:
    """Build transient alignment descriptors that strictly preserve original display word text."""
    prepared: list[dict[str, Any]] = []
    default_lang = 'en' if (language or 'ar').strip().lower().startswith('en') else 'ar'
    for idx, w in enumerate(words):
        display_text = str(w.get('text', w.get('word', ''))).strip()
        is_ar = bool(_ARABIC_LETTER_RE.search(display_text))
        is_en = bool(_LATIN_LETTER_RE.search(display_text)) and not is_ar
        word_lang = 'en' if (is_en or (default_lang == 'en' and not is_ar)) else 'ar'
        align_text = (
            normalize_for_ctc_english(display_text)
            if word_lang == 'en'
            else normalize_for_ctc_arabic(display_text)
        )
        prepared.append({
            'index': idx,
            'display': display_text,
            'align_text': align_text,
            'align_lang': word_lang,
            'clitic_protected': has_arabic_clitic(display_text) if word_lang == 'ar' else False,
            'original': copy.deepcopy(w),
        })
    return prepared


# ---------------------------------------------------------------------------
# 3. Stage-2 CTC Forced Alignment (Numba JIT Viterbi + Clean Degradation)
# ---------------------------------------------------------------------------

def _ctc_viterbi_pure_python(
    emission_log_probs: Sequence[Sequence[float]],
    ext_tokens: Sequence[int],
    blank_id: int,
) -> list[int]:
    """Pure-Python CTC Viterbi trellis fallback (identical recurrence to Numba kernel)."""
    num_frames = len(emission_log_probs)
    num_states = len(ext_tokens)
    neg_inf = -1e30

    dp = [[neg_inf] * num_states for _ in range(num_frames)]
    back = [[0] * num_states for _ in range(num_frames)]

    dp[0][0] = float(emission_log_probs[0][ext_tokens[0]])
    if num_states > 1:
        dp[0][1] = float(emission_log_probs[0][ext_tokens[1]])

    for t in range(1, num_frames):
        row = emission_log_probs[t]
        prev = dp[t - 1]
        cur = dp[t]
        bcur = back[t]
        for s in range(num_states):
            best = prev[s]
            best_prev = s
            if s > 0 and prev[s - 1] > best:
                best = prev[s - 1]
                best_prev = s - 1
            if (
                s > 1
                and ext_tokens[s] != blank_id
                and ext_tokens[s] != ext_tokens[s - 2]
                and prev[s - 2] > best
            ):
                best = prev[s - 2]
                best_prev = s - 2
            cur[s] = best + float(row[ext_tokens[s]])
            bcur[s] = best_prev

    last_s = num_states - 1
    if num_states > 1 and dp[num_frames - 1][num_states - 2] > dp[num_frames - 1][num_states - 1]:
        last_s = num_states - 2

    path = [0] * num_frames
    s = last_s
    for t in range(num_frames - 1, -1, -1):
        path[t] = s
        s = back[t][s]
    return path


if njit is not None and np is not None:
    @njit(cache=False)
    def _ctc_viterbi_numba(emission_log_probs, ext_tokens, blank_id):  # pragma: no cover - JIT compiled
        num_frames = emission_log_probs.shape[0]
        num_states = ext_tokens.shape[0]
        neg_inf = -1e30

        dp = np.full((num_frames, num_states), neg_inf, dtype=np.float64)
        back = np.zeros((num_frames, num_states), dtype=np.int32)

        dp[0, 0] = emission_log_probs[0, ext_tokens[0]]
        if num_states > 1:
            dp[0, 1] = emission_log_probs[0, ext_tokens[1]]

        for t in range(1, num_frames):
            for s in range(num_states):
                best = dp[t - 1, s]
                best_prev = s
                if s > 0:
                    cand = dp[t - 1, s - 1]
                    if cand > best:
                        best = cand
                        best_prev = s - 1
                if s > 1 and ext_tokens[s] != blank_id and ext_tokens[s] != ext_tokens[s - 2]:
                    cand2 = dp[t - 1, s - 2]
                    if cand2 > best:
                        best = cand2
                        best_prev = s - 2
                dp[t, s] = best + emission_log_probs[t, ext_tokens[s]]
                back[t, s] = best_prev

        last_s = num_states - 1
        if num_states > 1 and dp[num_frames - 1, num_states - 2] > dp[num_frames - 1, num_states - 1]:
            last_s = num_states - 2

        path = np.zeros(num_frames, dtype=np.int32)
        s = last_s
        for t in range(num_frames - 1, -1, -1):
            path[t] = s
            s = back[t, s]
        return path
else:
    _ctc_viterbi_numba = None


def ctc_viterbi_align(
    emission_log_probs: Any,
    token_ids: Sequence[int],
    blank_id: int = 0,
) -> list[dict[str, Any]]:
    """Run CTC Viterbi forced alignment (Numba JIT when available, pure Python fallback otherwise).

    Returns one span dict per target token:
    {'token_index': i, 'token_id': tid, 'start_frame': int, 'end_frame': int, 'confidence': float}
    """
    tokens = [int(t) for t in token_ids]
    if not tokens:
        return []

    if np is not None:
        arr = np.asarray(emission_log_probs, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[0] == 0:
            return []
        num_frames = int(arr.shape[0])
        ext = np.empty(2 * len(tokens) + 1, dtype=np.int32)
        ext[0::2] = int(blank_id)
        ext[1::2] = np.asarray(tokens, dtype=np.int32)
        if _ctc_viterbi_numba is not None:
            path = _ctc_viterbi_numba(arr, ext, int(blank_id)).tolist()
        else:
            path = _ctc_viterbi_pure_python(arr.tolist(), ext.tolist(), int(blank_id))
        frame_scores = [float(arr[t, int(ext[s])]) for t, s in enumerate(path)]
    else:
        rows = [list(r) for r in emission_log_probs]
        if not rows:
            return []
        num_frames = len(rows)
        ext_list = [int(blank_id)] * (2 * len(tokens) + 1)
        for i, tid in enumerate(tokens):
            ext_list[2 * i + 1] = tid
        path = _ctc_viterbi_pure_python(rows, ext_list, int(blank_id))
        frame_scores = [float(rows[t][ext_list[s]]) for t, s in enumerate(path)]

    spans: dict[int, list[int]] = {}
    for t, state in enumerate(path):
        if state % 2 == 1:
            tok_idx = (state - 1) // 2
            spans.setdefault(tok_idx, []).append(t)

    results: list[dict[str, Any]] = []
    last_end = 0
    for i, tid in enumerate(tokens):
        frames = spans.get(i)
        if frames:
            sf = frames[0]
            ef = frames[-1] + 1
            mean_lp = sum(frame_scores[f] for f in frames) / len(frames)
            conf = max(0.0, min(1.0, math.exp(min(0.0, mean_lp))))
            last_end = ef
        else:
            sf = min(last_end, max(0, num_frames - 1))
            ef = min(num_frames, sf + 1)
            conf = 0.0
            last_end = ef
        results.append({
            'token_index': i,
            'token_id': tid,
            'start_frame': sf,
            'end_frame': ef,
            'confidence': round(conf, 4),
        })
    return results


def postprocess_aligned_words(
    words: Sequence[dict[str, Any]],
    *,
    onset_comp_ms: float = 25.0,
    micro_gap_ms: float = 60.0,
    review_conf_threshold: float = 0.55,
    min_time: float = 0.0,
    max_time: float | None = None,
) -> list[dict[str, Any]]:
    """Post-process aligned words with onset compensation, micro-gap merging, clitic preservation, and review flags.

    - Strictly preserves original display `text` and Arabic clitics (`و/ب/ل/ال`).
    - Shifts each word onset earlier by `onset_comp_ms` (default 25 ms), clamped to previous word's end.
    - Merges micro-gaps `< micro_gap_ms` (default 60 ms) by extending previous word end to next word start.
    - Attaches `confidence` and `needs_review` based on `review_conf_threshold`.
    """
    onset_s = max(0.0, float(onset_comp_ms) / 1000.0)
    micro_gap_s = max(0.0, float(micro_gap_ms) / 1000.0)
    thresh = float(review_conf_threshold)
    floor_t = max(0.0, float(min_time))
    ceil_t = float(max_time) if max_time is not None else None

    out: list[dict[str, Any]] = []
    for raw in words:
        item = copy.deepcopy(raw)
        display_text = str(item.get('text', item.get('word', ''))).strip()
        item['text'] = display_text

        start = float(item.get('start', floor_t))
        end = float(item.get('end', start))
        if not math.isfinite(start):
            start = floor_t
        if not math.isfinite(end):
            end = start

        prev_end = out[-1]['end'] if out else floor_t
        shifted_start = max(prev_end, floor_t, start - onset_s)
        if ceil_t is not None:
            end = min(ceil_t, end)
            shifted_start = min(shifted_start, max(floor_t, ceil_t - 0.001))
        if end <= shifted_start:
            end = shifted_start + 0.001
            if ceil_t is not None and end > ceil_t:
                end = ceil_t

        item['start'] = round(shifted_start, 3)
        item['end'] = round(end, 3)

        # Merge micro-gap < 60ms so kinetic highlights stay fluid without touching >= 60ms breaths.
        if out:
            gap = item['start'] - out[-1]['end']
            if 0.0 < gap < micro_gap_s:
                out[-1]['end'] = item['start']

        raw_conf = item.get('confidence')
        if raw_conf is None:
            raw_conf = item.get('align_confidence')
        if raw_conf is None:
            raw_conf = item.get('asr_probability')

        if raw_conf is not None and math.isfinite(float(raw_conf)):
            conf = max(0.0, min(1.0, float(raw_conf)))
            item['confidence'] = round(conf, 3)
            low_conf = conf < thresh
        else:
            item['confidence'] = None
            low_conf = True

        # Preserve explicit True review flags (e.g., fallback words), otherwise threshold by confidence.
        item['needs_review'] = bool(item.get('alignment_fallback')) or low_conf
        if has_arabic_clitic(display_text):
            item['clitic_preserved'] = True
        out.append(item)

    return out


def align_words_ctc(
    audio_f32_path: str | Path,
    words: Sequence[dict[str, Any]],
    data_dir: str | Path | None,
    language: str = 'ar',
    *,
    model_id: str | None = None,
    sr: int = 16000,
    onset_comp_ms: float = 25.0,
    micro_gap_ms: float = 60.0,
    review_conf_threshold: float = 0.55,
) -> dict[str, Any]:
    """Run local Stage-2 CTC forced alignment using only vetted commercial-safe Apache-2.0 models.

    Always validates the model against COMMERCIAL_SAFE_MODELS first (rejecting MMS / CC-BY-NC models).
    If optional dependencies (`transformers` / `torch` / `ctc_forced_aligner`) or cached weights under
    `<data_dir>/models/` are not installed, degrades cleanly with `aligned=False` without crashing ASR.
    """
    spec = get_model_spec(language=language, model_id=model_id)
    chosen_model = spec['model_id']
    safe_words = [copy.deepcopy(w) for w in words]

    if not safe_words:
        return {
            'aligned': False,
            'reason': 'no_words_to_align',
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'words': [],
            'needs_review': False,
        }

    local_model_dir = resolve_local_model_dir(chosen_model, data_dir)
    if local_model_dir is None:
        return {
            'aligned': False,
            'reason': (
                f'cached_model_weights_not_found: expected local Apache-2.0 weights for '
                f'{chosen_model} under <data_dir>/models/'
            ),
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'words': safe_words,
            'needs_review': True,
        }

    try:
        import torch  # type: ignore
    except ImportError:
        return {
            'aligned': False,
            'reason': 'missing_optional_dependency: torch is not installed in active environment',
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'words': safe_words,
            'needs_review': True,
        }

    try:
        from transformers import AutoProcessor, Wav2Vec2ForCTC  # type: ignore
    except ImportError:
        return {
            'aligned': False,
            'reason': (
                'missing_optional_dependency: transformers (or ctc-forced-aligner) is not installed; '
                'degrading cleanly to Stage-1 ASR timestamps'
            ),
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'words': safe_words,
            'needs_review': True,
        }

    try:
        samples, sample_rate = load_audio_f32(audio_f32_path, sr=sr)
        if len(samples) == 0:
            return {
                'aligned': False,
                'reason': 'empty_audio',
                'model_id': chosen_model,
                'license': spec['license'],
                'notices': list(ALIGNER_DEPENDENCY_NOTICES),
                'words': safe_words,
                'needs_review': True,
            }

        audio_np = np.asarray(samples, dtype=np.float32) if np is not None else samples
        duration = len(samples) / float(sample_rate)

        processor = AutoProcessor.from_pretrained(str(local_model_dir), local_files_only=True)
        model = Wav2Vec2ForCTC.from_pretrained(str(local_model_dir), local_files_only=True)
        model.eval()

        vocab = processor.tokenizer.get_vocab()
        blank_id = int(getattr(processor.tokenizer, 'pad_token_id', 0) or 0)
        word_delim_id = vocab.get('|', vocab.get(' '))

        prepared = prepare_alignment_words(safe_words, language=spec['language'])

        # Map each word's normalized alignment characters to vocab token IDs while preserving display words.
        flat_token_ids: list[int] = []
        word_token_ranges: list[tuple[int, int] | None] = []
        for idx, item in enumerate(prepared):
            toks = [vocab[ch] for ch in item['align_text'] if ch in vocab and vocab[ch] != blank_id]
            if toks:
                start_i = len(flat_token_ids)
                flat_token_ids.extend(toks)
                end_i = len(flat_token_ids)
                word_token_ranges.append((start_i, end_i))
                if word_delim_id is not None and idx < len(prepared) - 1:
                    flat_token_ids.append(int(word_delim_id))
            else:
                word_token_ranges.append(None)

        if not flat_token_ids:
            return {
                'aligned': False,
                'reason': 'no_in_vocab_tokens',
                'model_id': chosen_model,
                'license': spec['license'],
                'notices': list(ALIGNER_DEPENDENCY_NOTICES),
                'words': safe_words,
                'needs_review': True,
            }

        with torch.no_grad():
            inputs = processor(audio_np, sampling_rate=sample_rate, return_tensors='pt')
            logits = model(**inputs).logits[0]
            log_probs = torch.log_softmax(logits, dim=-1).cpu().numpy()

        num_frames = int(log_probs.shape[0])
        sec_per_frame = duration / float(max(1, num_frames))
        token_spans = ctc_viterbi_align(log_probs, flat_token_ids, blank_id=blank_id)

        raw_aligned: list[dict[str, Any]] = []
        for item, span_range in zip(prepared, word_token_ranges):
            word_out = copy.deepcopy(item['original'])
            # Strictly preserve original display text for captions.
            word_out['text'] = item['display']
            if span_range is not None:
                s_idx, e_idx = span_range
                slice_spans = token_spans[s_idx:e_idx]
                w_start = slice_spans[0]['start_frame'] * sec_per_frame
                w_end = slice_spans[-1]['end_frame'] * sec_per_frame
                mean_conf = sum(sp['confidence'] for sp in slice_spans) / max(1, len(slice_spans))
                word_out['start'] = w_start
                word_out['end'] = max(w_end, w_start + sec_per_frame)
                word_out['confidence'] = round(mean_conf, 3)
                word_out['alignment_fallback'] = False
            else:
                word_out['confidence'] = 0.0
                word_out['alignment_fallback'] = True
            raw_aligned.append(word_out)

        final_words = postprocess_aligned_words(
            raw_aligned,
            onset_comp_ms=onset_comp_ms,
            micro_gap_ms=micro_gap_ms,
            review_conf_threshold=review_conf_threshold,
            min_time=0.0,
            max_time=duration,
        )
        return {
            'aligned': True,
            'reason': 'ok',
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'engine': 'wav2vec2-ctc+numba' if _ctc_viterbi_numba is not None else 'wav2vec2-ctc',
            'words': final_words,
            'needs_review': any(w.get('needs_review', True) for w in final_words),
        }
    except CommercialLicenseError:
        raise
    except Exception as exc:  # pragma: no cover - defensive runtime degradation
        return {
            'aligned': False,
            'reason': f'alignment_runtime_fallback: {type(exc).__name__}: {exc}',
            'model_id': chosen_model,
            'license': spec['license'],
            'notices': list(ALIGNER_DEPENDENCY_NOTICES),
            'words': safe_words,
            'needs_review': True,
        }


# ---------------------------------------------------------------------------
# 4. Local Acoustic Prosody Extraction (Pure NumPy + stdlib fallback)
# ---------------------------------------------------------------------------

def load_audio_f32(audio_f32_path_or_array: Any, sr: int = 16000) -> tuple[Any, int]:
    """Load mono float32 audio in [-1, 1] from raw .f32 path, .wav path, numpy array, or sequence."""
    if isinstance(audio_f32_path_or_array, (str, os.PathLike)):
        path = Path(audio_f32_path_or_array)
        header = path.read_bytes()[:4] if path.exists() else b''
        if header == b'RIFF':
            with wave.open(str(path), 'rb') as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                wav_sr = wf.getframerate()
                nframes = wf.getnframes()
                raw = wf.readframes(nframes)
            if sampwidth == 2:
                if np is not None:
                    data = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
                    if channels > 1:
                        data = data.reshape(-1, channels).mean(axis=1)
                    return data, wav_sr
                arr = array.array('h')
                arr.frombytes(raw)
                if channels > 1:
                    mono = [
                        sum(arr[i : i + channels]) / (channels * 32768.0)
                        for i in range(0, len(arr), channels)
                    ]
                    return array.array('f', mono), wav_sr
                return array.array('f', (v / 32768.0 for v in arr)), wav_sr
            if sampwidth == 4:
                if np is not None:
                    data = np.frombuffer(raw, dtype='<i4').astype(np.float32) / 2147483648.0
                    if channels > 1:
                        data = data.reshape(-1, channels).mean(axis=1)
                    return data, wav_sr
                arr = array.array('i')
                arr.frombytes(raw)
                if channels > 1:
                    mono = [
                        sum(arr[i : i + channels]) / (channels * 2147483648.0)
                        for i in range(0, len(arr), channels)
                    ]
                    return array.array('f', mono), wav_sr
                return array.array('f', (v / 2147483648.0 for v in arr)), wav_sr
            if sampwidth == 1:
                vals = [((b - 128) / 128.0) for b in raw]
                if channels > 1:
                    vals = [
                        sum(vals[i : i + channels]) / channels
                        for i in range(0, len(vals), channels)
                    ]
                if np is not None:
                    return np.asarray(vals, dtype=np.float32), wav_sr
                return array.array('f', vals), wav_sr
            raise ValueError(f'Unsupported WAV sample width: {sampwidth} bytes')

        # Raw float32 little-endian PCM (.f32)
        if np is not None:
            if path.stat().st_size == 0:
                return np.zeros(0, dtype=np.float32), sr
            return np.memmap(path, dtype='<f4', mode='r'), sr
        raw = path.read_bytes()
        n = len(raw) // 4
        if n == 0:
            return array.array('f'), sr
        arr = array.array('f')
        arr.frombytes(raw[: n * 4])
        return arr, sr

    if np is not None:
        return np.asarray(audio_f32_path_or_array, dtype=np.float32).reshape(-1), sr
    if isinstance(audio_f32_path_or_array, array.array) and audio_f32_path_or_array.typecode == 'f':
        return audio_f32_path_or_array, sr
    return array.array('f', (float(v) for v in audio_f32_path_or_array)), sr


def classify_pause(pause_sec: float) -> dict[str, Any]:
    """Classify post-word pause into micro_breath, clause_boundary, or dead_air (never clamping to 0ms)."""
    p = max(0.0, float(pause_sec))
    ms = round(p * 1000.0, 1)
    if p < 0.080:
        return {
            'gap_type': 'continuous',
            'action': 'keep',
            'duration_ms': ms,
            'clamp_target_ms': None,
        }
    if p <= 0.220:
        return {
            'gap_type': 'micro_breath',
            'action': 'preserve',
            'duration_ms': ms,
            'clamp_target_ms': None,
        }
    if p <= 0.450:
        return {
            'gap_type': 'clause_boundary',
            'action': 'cut_anchor',
            'duration_ms': ms,
            'clamp_target_ms': None,
        }
    # Dead air (>450ms): clamp target strictly inside 180..240ms, NEVER 0ms.
    clamp_ms = int(round(min(240.0, max(180.0, 180.0 + min(60.0, (p - 0.450) * 60.0)))))
    return {
        'gap_type': 'dead_air',
        'action': 'clamp',
        'duration_ms': ms,
        'clamp_target_ms': clamp_ms,
    }


def _estimate_word_pitch_numpy(segment: Any, sr: int, fmin: float = 75.0, fmax: float = 350.0) -> tuple[float, float]:
    """Estimate (f0_mean_hz, delta_f0_hz) on a word slice via batched FFT autocorrelation in pure NumPy."""
    n = len(segment)
    win = max(64, int(round(sr * 0.030)))
    hop = max(32, int(round(sr * 0.015)))
    lag_min = max(2, int(sr / fmax))
    lag_max = min(win - 2, int(sr / fmin))
    if n < lag_max + 4 or lag_max <= lag_min:
        return 0.0, 0.0

    if n < win:
        padded = np.zeros(win, dtype=np.float32)
        padded[:n] = segment
        frames = padded[None, :]
    else:
        num_frames = 1 + (n - win) // hop
        starts = np.arange(num_frames) * hop
        idx = starts[:, None] + np.arange(win)[None, :]
        frames = segment[idx].astype(np.float32, copy=False)

    # DC removal + RMS voicing gate
    frames = frames - frames.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    voiced_mask = rms > 0.003
    if not np.any(voiced_mask):
        return 0.0, 0.0
    v_frames = frames[voiced_mask]
    frame_times = (np.nonzero(voiced_mask)[0] * hop + win * 0.5) / float(sr)

    hann = np.hanning(win).astype(np.float32)
    w_frames = v_frames * hann[None, :]
    nfft = 1 << (2 * win - 1).bit_length()
    spec = np.fft.rfft(w_frames, n=nfft, axis=1)
    acf = np.fft.irfft(spec.real * spec.real + spec.imag * spec.imag, n=nfft, axis=1)
    r0 = acf[:, 0] + 1e-12
    region = acf[:, lag_min : lag_max + 1] / r0[:, None]

    peak_rel = np.argmax(region, axis=1)
    peak_val = region[np.arange(region.shape[0]), peak_rel]
    good = peak_val >= 0.30
    if not np.any(good):
        return 0.0, 0.0

    good_idx = np.nonzero(good)[0]
    f0s: list[float] = []
    ts: list[float] = []
    for k in good_idx:
        pr = int(peak_rel[k])
        lag = float(lag_min + pr)
        # Parabolic interpolation around peak lag
        if 0 < pr < region.shape[1] - 1:
            y0 = float(region[k, pr - 1])
            y1 = float(region[k, pr])
            y2 = float(region[k, pr + 1])
            denom = (y0 - 2.0 * y1 + y2)
            if abs(denom) > 1e-9:
                lag += 0.5 * (y0 - y2) / denom
        if lag > 0:
            f0s.append(float(sr) / lag)
            ts.append(float(frame_times[k]))

    if not f0s:
        return 0.0, 0.0

    f0_arr = np.asarray(f0s, dtype=np.float64)
    mean_f0 = float(np.median(f0_arr))
    if len(f0s) < 2:
        return mean_f0, 0.0

    t_arr = np.asarray(ts, dtype=np.float64)
    t_span = float(t_arr[-1] - t_arr[0])
    if t_span <= 1e-6:
        return mean_f0, 0.0
    t_c = t_arr - t_arr.mean()
    denom = float(np.dot(t_c, t_c))
    if denom <= 1e-12:
        return mean_f0, 0.0
    slope = float(np.dot(t_c, f0_arr - f0_arr.mean()) / denom)
    delta_f0 = slope * (n / float(sr))
    return mean_f0, delta_f0


def _estimate_word_pitch_stdlib(segment: Sequence[float], sr: int, fmin: float = 75.0, fmax: float = 350.0) -> tuple[float, float]:
    """Pure-Python autocorrelation F0 estimator (used only when numpy is absent)."""
    # Decimate 2x to 8kHz for fast pure-Python autocorrelation while preserving 75-350 Hz pitch cleanly.
    decim = 2 if sr >= 16000 else 1
    eff_sr = sr / float(decim)
    sig = [segment[i] for i in range(0, len(segment), decim)]
    n = len(sig)
    win = max(32, int(round(eff_sr * 0.030)))
    hop = max(16, int(round(eff_sr * 0.020)))
    lag_min = max(2, int(eff_sr / fmax))
    lag_max = min(win - 2, int(eff_sr / fmin))
    if n < lag_max + 4 or lag_max <= lag_min:
        return 0.0, 0.0

    starts = [0] if n < win else list(range(0, n - win + 1, hop))
    # Cap analyzed frames per word in pure-Python fallback to stay fast on long stretches.
    if len(starts) > 24:
        step = max(1, len(starts) // 24)
        starts = starts[::step]

    f0s: list[float] = []
    ts: list[float] = []
    for st in starts:
        fr = sig[st : st + win]
        m = len(fr)
        if m < lag_max + 2:
            continue
        mean_v = sum(fr) / m
        centered = [v - mean_v for v in fr]
        r0 = sum(v * v for v in centered)
        if math.sqrt(r0 / m) <= 0.003 or r0 <= 1e-12:
            continue
        best_lag = lag_min
        best_val = -1.0
        vals: list[float] = []
        for lag in range(lag_min, lag_max + 1):
            acc = 0.0
            limit = m - lag
            for j in range(limit):
                acc += centered[j] * centered[j + lag]
            nv = acc / r0
            vals.append(nv)
            if nv > best_val:
                best_val = nv
                best_lag = lag
        if best_val >= 0.30:
            pr = best_lag - lag_min
            lag_f = float(best_lag)
            if 0 < pr < len(vals) - 1:
                denom = vals[pr - 1] - 2.0 * vals[pr] + vals[pr + 1]
                if abs(denom) > 1e-9:
                    lag_f += 0.5 * (vals[pr - 1] - vals[pr + 1]) / denom
            f0s.append(eff_sr / lag_f)
            ts.append((st + m * 0.5) / eff_sr)

    if not f0s:
        return 0.0, 0.0
    sorted_f0 = sorted(f0s)
    mean_f0 = sorted_f0[len(sorted_f0) // 2]
    if len(f0s) < 2:
        return mean_f0, 0.0
    t_mean = sum(ts) / len(ts)
    f_mean = sum(f0s) / len(f0s)
    denom = sum((t - t_mean) ** 2 for t in ts)
    if denom <= 1e-12:
        return mean_f0, 0.0
    slope = sum((t - t_mean) * (f - f_mean) for t, f in zip(ts, f0s)) / denom
    delta_f0 = slope * (len(segment) / float(sr))
    return mean_f0, delta_f0


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-min(50.0, x))
        return 1.0 / (1.0 + z)
    z = math.exp(max(-50.0, x))
    return z / (1.0 + z)


def _median(vals: Sequence[float], default: float = 0.0) -> float:
    if not vals:
        return default
    s = sorted(vals)
    mid = len(s) // 2
    if len(s) % 2 == 1:
        return float(s[mid])
    return 0.5 * (float(s[mid - 1]) + float(s[mid]))


def extract_prosody(
    audio_f32_path_or_array: Any,
    words: Sequence[dict[str, Any]],
    sr: int = 16000,
) -> dict[str, Any]:
    """Extract per-word local acoustic prosody & gap classification with ZERO extra ML models.

    Pure NumPy path runs in <0.3s per minute of 16kHz audio; falls back cleanly to stdlib if numpy
    is unavailable in system python3.
    """
    samples, actual_sr = load_audio_f32(audio_f32_path_or_array, sr=sr)
    n_samples = len(samples)
    duration = n_samples / float(actual_sr) if actual_sr > 0 else 0.0
    engine = 'numpy' if np is not None else 'stdlib'

    if not words:
        return {
            'words': [],
            'gaps': [],
            'emphasis_indices': [],
            'emphasis_words': [],
            'summary': {
                'word_count': 0,
                'duration_sec': round(duration, 3),
                'mean_emphasis': 0.0,
                'max_emphasis': 0.0,
                'micro_breath_count': 0,
                'clause_boundary_count': 0,
                'dead_air_count': 0,
                'engine': engine,
            },
        }

    # 1. Build 20ms frame-level RMS & active-speech mask for O(1) rolling 5s speech baseline.
    frame_hop = max(1, int(round(actual_sr * 0.020)))
    num_frames = max(1, (n_samples + frame_hop - 1) // frame_hop)
    half_win_frames = max(1, int(round(2.5 / 0.020)))

    if np is not None and n_samples > 0:
        usable = (n_samples // frame_hop) * frame_hop
        if usable > 0:
            framed = np.asarray(samples[:usable], dtype=np.float32).reshape(-1, frame_hop)
            f_rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
            f_db = 20.0 * np.log10(np.maximum(f_rms, 1e-6))
            if usable < n_samples:
                tail = np.asarray(samples[usable:], dtype=np.float32)
                tail_rms = float(np.sqrt(np.mean(tail * tail) + 1e-12))
                f_db = np.concatenate([f_db, np.array([20.0 * math.log10(max(tail_rms, 1e-6))], dtype=np.float32)])
        else:
            tail = np.asarray(samples, dtype=np.float32)
            tail_rms = float(np.sqrt(np.mean(tail * tail) + 1e-12))
            f_db = np.array([20.0 * math.log10(max(tail_rms, 1e-6))], dtype=np.float32)
        num_frames = len(f_db)
        speech_mask = np.zeros(num_frames, dtype=np.float64)
        for w in words:
            ws = max(0, min(num_frames, int(float(w.get('start', 0.0)) * actual_sr) // frame_hop))
            we = max(ws + 1, min(num_frames, int(math.ceil(float(w.get('end', 0.0)) * actual_sr / frame_hop))))
            speech_mask[ws:we] = 1.0
        prefix_mask = np.concatenate([np.zeros(1), np.cumsum(speech_mask)])
        prefix_db = np.concatenate([np.zeros(1), np.cumsum(f_db.astype(np.float64) * speech_mask)])
    else:
        f_db_list: list[float] = []
        for fi in range(0, n_samples, frame_hop):
            chunk = samples[fi : min(n_samples, fi + frame_hop)]
            rms_v = math.sqrt(sum(v * v for v in chunk) / max(1, len(chunk)) + 1e-12)
            f_db_list.append(20.0 * math.log10(max(rms_v, 1e-6)))
        if not f_db_list:
            f_db_list = [-120.0]
        num_frames = len(f_db_list)
        speech_mask_list = [0.0] * num_frames
        for w in words:
            ws = max(0, min(num_frames, int(float(w.get('start', 0.0)) * actual_sr) // frame_hop))
            we = max(ws + 1, min(num_frames, int(math.ceil(float(w.get('end', 0.0)) * actual_sr / frame_hop))))
            for idx in range(ws, we):
                speech_mask_list[idx] = 1.0
        prefix_mask_list = [0.0]
        prefix_db_list = [0.0]
        for dbv, mv in zip(f_db_list, speech_mask_list):
            prefix_mask_list.append(prefix_mask_list[-1] + mv)
            prefix_db_list.append(prefix_db_list[-1] + dbv * mv)

    # 2. Extract raw acoustic features per word.
    word_records: list[dict[str, Any]] = []
    sec_per_chars: list[float] = []
    voiced_f0_means: list[float] = []

    for i, w in enumerate(words):
        text = str(w.get('text', w.get('word', ''))).strip()
        w_start = max(0.0, float(w.get('start', 0.0)))
        w_end = max(w_start, float(w.get('end', w_start)))
        w_dur = max(0.001, w_end - w_start)

        s_idx = max(0, min(n_samples, int(round(w_start * actual_sr))))
        e_idx = max(s_idx, min(n_samples, int(round(w_end * actual_sr))))

        if e_idx > s_idx:
            seg = samples[s_idx:e_idx]
            if np is not None:
                seg_np = np.asarray(seg, dtype=np.float32)
                w_rms = float(np.sqrt(np.mean(seg_np * seg_np) + 1e-12))
                f0_mean, delta_f0 = _estimate_word_pitch_numpy(seg_np, actual_sr)
            else:
                w_rms = math.sqrt(sum(v * v for v in seg) / len(seg) + 1e-12)
                f0_mean, delta_f0 = _estimate_word_pitch_stdlib(seg, actual_sr)
            rms_db = 20.0 * math.log10(max(w_rms, 1e-6))
        else:
            rms_db = -120.0
            f0_mean, delta_f0 = 0.0, 0.0

        # Rolling 5s active-speech mean dB centered at word midpoint
        mid_frame = max(0, min(num_frames - 1, int(round(((w_start + w_end) * 0.5) * actual_sr / frame_hop))))
        lo_f = max(0, mid_frame - half_win_frames)
        hi_f = min(num_frames, mid_frame + half_win_frames + 1)
        if np is not None and n_samples > 0:
            active_cnt = float(prefix_mask[hi_f] - prefix_mask[lo_f])
            active_sum = float(prefix_db[hi_f] - prefix_db[lo_f])
        else:
            active_cnt = prefix_mask_list[hi_f] - prefix_mask_list[lo_f]
            active_sum = prefix_db_list[hi_f] - prefix_db_list[lo_f]
        rolling_db = (active_sum / active_cnt) if active_cnt > 0 else rms_db
        delta_rms_db = rms_db - rolling_db

        # Effective phoneme/character length for duration stretch
        clean_ar = normalize_for_ctc_arabic(text).replace(' ', '')
        clean_en = re.sub(r'[^A-Za-z0-9]+', '', text)
        eff_chars = max(1, len(clean_ar) if clean_ar else len(clean_en))
        spc = w_dur / float(eff_chars)
        sec_per_chars.append(spc)
        if f0_mean > 0:
            voiced_f0_means.append(f0_mean)

        if i < len(words) - 1:
            next_start = float(words[i + 1].get('start', w_end))
            pause_after = max(0.0, next_start - w_end)
        else:
            pause_after = max(0.0, duration - w_end) if duration > w_end else 0.0

        gap_info = classify_pause(pause_after)
        word_records.append({
            'original': copy.deepcopy(w),
            'text': text,
            'start': round(w_start, 3),
            'end': round(w_end, 3),
            'rms_db': rms_db,
            'delta_rms_db': delta_rms_db,
            'f0_mean_hz': f0_mean,
            'delta_f0_hz': delta_f0,
            'sec_per_char': spc,
            'pause_after': pause_after,
            'gap_info': gap_info,
        })

    # 3. Speaker baselines & normalized composite emphasis score E_i in [0, 1].
    median_spc = max(0.025, min(0.30, _median(sec_per_chars, default=0.075)))
    baseline_f0 = _median(voiced_f0_means, default=0.0)

    delta_rms_vals = [r['delta_rms_db'] for r in word_records]
    rms_mean = sum(delta_rms_vals) / len(delta_rms_vals)
    rms_std = math.sqrt(sum((v - rms_mean) ** 2 for v in delta_rms_vals) / len(delta_rms_vals))

    enriched_words: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    micro_breath_count = 0
    clause_boundary_count = 0
    dead_air_count = 0

    for i, r in enumerate(word_records):
        stretch = r['sec_per_char'] / median_spc

        # Component 1 (0.40): Delta RMS normalized to [0, 1]
        abs_rms_z = r['delta_rms_db'] / 3.5
        if rms_std > 0.5 and len(word_records) >= 2:
            rel_rms_z = (r['delta_rms_db'] - rms_mean) / rms_std
            rms_z = 0.55 * abs_rms_z + 0.45 * rel_rms_z
        else:
            rms_z = abs_rms_z
        rms_score = _sigmoid(rms_z)

        # Component 2 (0.25): |dF0| (semitone slope + baseline pitch jump) normalized to [0, 1]
        if r['f0_mean_hz'] > 0:
            slope_st = abs(12.0 * math.log2(max(0.25, (r['f0_mean_hz'] + r['delta_f0_hz']) / r['f0_mean_hz'])))
            base_st = (
                abs(12.0 * math.log2(r['f0_mean_hz'] / baseline_f0))
                if baseline_f0 > 0
                else 0.0
            )
            eff_df0_st = max(slope_st, 0.5 * base_st)
            f0_score = 1.0 - math.exp(-eff_df0_st / 4.0)
        else:
            f0_score = 0.0

        # Component 3 (0.20): Word duration stretch normalized to [0, 1]
        stretch_score = _sigmoid(3.2 * (stretch - 1.0))

        # Component 4 (0.15): Post-word pause indicator (>220ms strong, 80-220ms gentle)
        if r['pause_after'] > 0.220:
            pause_score = 1.0
        elif r['pause_after'] >= 0.080:
            pause_score = 0.35
        else:
            pause_score = 0.0

        emphasis = max(
            0.0,
            min(1.0, 0.40 * rms_score + 0.25 * f0_score + 0.20 * stretch_score + 0.15 * pause_score),
        )

        gtype = r['gap_info']['gap_type']
        if gtype == 'micro_breath':
            micro_breath_count += 1
        elif gtype == 'clause_boundary':
            clause_boundary_count += 1
        elif gtype == 'dead_air':
            dead_air_count += 1

        if gtype != 'continuous':
            gaps.append({
                'after_index': i,
                'start': r['end'],
                'end': round(r['end'] + r['pause_after'], 3),
                'duration_ms': r['gap_info']['duration_ms'],
                'gap_type': gtype,
                'action': r['gap_info']['action'],
                'clamp_target_ms': r['gap_info']['clamp_target_ms'],
            })

        w_out = r['original']
        w_out['text'] = r['text']
        w_out['start'] = r['start']
        w_out['end'] = r['end']
        w_out['delta_rms_db'] = round(r['delta_rms_db'], 2)
        w_out['f0_mean_hz'] = round(r['f0_mean_hz'], 1)
        w_out['delta_f0_hz'] = round(r['delta_f0_hz'], 1)
        w_out['duration_stretch'] = round(stretch, 3)
        w_out['pause_after'] = round(r['pause_after'], 3)
        w_out['gap_type'] = gtype
        w_out['clamp_target_ms'] = r['gap_info']['clamp_target_ms']
        w_out['emphasis'] = round(emphasis, 3)
        w_out['is_emphasis'] = False
        enriched_words.append(w_out)

    # 4. Mark top prosodic emphasis candidates cleanly.
    scores = [w['emphasis'] for w in enriched_words]
    mean_e = sum(scores) / len(scores)
    std_e = math.sqrt(sum((v - mean_e) ** 2 for v in scores) / len(scores))
    max_e = max(scores)
    min_e = min(scores)

    cand_limit = max(1, int(round(len(enriched_words) * 0.25)))
    threshold = max(0.55, mean_e + 0.5 * std_e)
    ranked = sorted(range(len(enriched_words)), key=lambda idx: enriched_words[idx]['emphasis'], reverse=True)
    emphasis_indices: list[int] = []
    for idx in ranked:
        e_val = enriched_words[idx]['emphasis']
        if len(emphasis_indices) < cand_limit and e_val >= threshold:
            emphasis_indices.append(idx)
    if not emphasis_indices and (max_e - min_e >= 0.12) and max_e >= 0.45:
        emphasis_indices.append(ranked[0])

    for idx in emphasis_indices:
        enriched_words[idx]['is_emphasis'] = True
    emphasis_indices.sort()

    return {
        'words': enriched_words,
        'gaps': gaps,
        'emphasis_indices': emphasis_indices,
        'emphasis_words': [enriched_words[i]['text'] for i in emphasis_indices],
        'summary': {
            'word_count': len(enriched_words),
            'duration_sec': round(duration, 3),
            'mean_emphasis': round(mean_e, 3),
            'max_emphasis': round(max_e, 3),
            'micro_breath_count': micro_breath_count,
            'clause_boundary_count': clause_boundary_count,
            'dead_air_count': dead_air_count,
            'engine': engine,
        },
    }


def format_prosody_transcript(
    segments: Sequence[dict[str, Any]] | None,
    words: Sequence[dict[str, Any]] | None = None,
) -> str:
    """Produce a compact AI-ready prosody-annotated transcript.

    Example line:
        [0.00-1.85 | E=0.92 | pause=0.31s] "أكبر غلطة يسووها أصحاب المشاريع"
    """
    segs = list(segments or [])
    flat_words = list(words or [])

    if not segs and flat_words:
        # Group word list into natural clauses when only word entries are supplied.
        cur: list[dict[str, Any]] = []
        for w in flat_words:
            cur.append(w)
            gtype = w.get('gap_type', 'continuous')
            text = str(w.get('text', ''))
            if gtype in ('clause_boundary', 'dead_air') or re.search(r'[.!؟?؛]$', text):
                segs.append({
                    'start': cur[0]['start'],
                    'end': cur[-1]['end'],
                    'text': ' '.join(str(x.get('text', '')).strip() for x in cur if str(x.get('text', '')).strip()),
                    'words': cur,
                })
                cur = []
        if cur:
            segs.append({
                'start': cur[0]['start'],
                'end': cur[-1]['end'],
                'text': ' '.join(str(x.get('text', '')).strip() for x in cur if str(x.get('text', '')).strip()),
                'words': cur,
            })

    lines: list[str] = []
    for idx, seg in enumerate(segs):
        text = str(seg.get('text', '')).strip()
        if not text:
            continue
        start = float(seg.get('start', 0.0))
        end = float(seg.get('end', start))

        seg_words = list(seg.get('words') or [])
        if flat_words and (not seg_words or all('emphasis' not in w for w in seg_words)):
            matched = [
                w for w in flat_words
                if float(w.get('start', -1.0)) >= start - 0.05 and float(w.get('end', -1.0)) <= end + 0.05
            ]
            if matched:
                seg_words = matched

        emph_vals = [float(w['emphasis']) for w in seg_words if w.get('emphasis') is not None]
        if emph_vals:
            seg_e = max(emph_vals)
        elif seg.get('emphasis') is not None:
            seg_e = float(seg['emphasis'])
        else:
            seg_e = 0.0

        pause_val: float | None = None
        if seg_words and seg_words[-1].get('pause_after') is not None:
            pause_val = float(seg_words[-1]['pause_after'])
        elif seg.get('pause_after') is not None:
            pause_val = float(seg['pause_after'])
        elif idx < len(segs) - 1:
            pause_val = max(0.0, float(segs[idx + 1].get('start', end)) - end)
        else:
            pause_val = 0.0

        escaped = text.replace('"', '\\"')
        lines.append(f'[{start:.2f}-{end:.2f} | E={seg_e:.2f} | pause={pause_val:.2f}s] "{escaped}"')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# 5. Footage Framing & Light-Point Sampler
# ---------------------------------------------------------------------------

def _find_binary(name: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env_key = f'SADEQ_{name.upper()}'
    if os.environ.get(env_key):
        return os.environ[env_key]
    found = shutil.which(name)
    if found:
        return found
    for prefix in ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin'):
        cand = Path(prefix) / name
        if cand.exists():
            return str(cand)
    return name


def _probe_video_display_geometry(video_path: Path, ffprobe_bin: str) -> dict[str, Any]:
    """Probe duration and effective display (width, height) respecting portrait rotation metadata."""
    cmd = [
        ffprobe_bin,
        '-v', 'error',
        '-print_format', 'json',
        '-show_format',
        '-show_streams',
        str(video_path),
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=30)
    data = json.loads(proc.stdout or '{}')
    vstreams = [s for s in data.get('streams', []) if s.get('codec_type') == 'video']
    if not vstreams:
        raise ValueError(f'No video stream found in {video_path}')
    vs = vstreams[0]
    w = int(vs.get('width', 0))
    h = int(vs.get('height', 0))

    rotation = 0
    tags = vs.get('tags') or {}
    if 'rotate' in tags:
        try:
            rotation = int(round(float(tags['rotate'])))
        except (TypeError, ValueError):
            rotation = 0
    for sd in vs.get('side_data_list') or []:
        if 'rotation' in sd:
            try:
                rotation = int(round(float(sd['rotation'])))
            except (TypeError, ValueError):
                pass
    if abs(rotation) % 180 == 90:
        w, h = h, w

    dur = 0.0
    for candidate in (vs.get('duration'), (data.get('format') or {}).get('duration')):
        if candidate is not None:
            try:
                val = float(candidate)
                if math.isfinite(val) and val > 0:
                    dur = val
                    break
            except (TypeError, ValueError):
                pass
    return {'width': w, 'height': h, 'duration': dur, 'rotation': rotation}


def _rgb_to_hex(rgb: Sequence[int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb[:3])
    return f'#{r:02x}{g:02x}{b:02x}'


def _rects_overlap(a: dict[str, float], b: dict[str, float], margin: float = 0.01) -> bool:
    ax1, ay1 = a['x'] - margin, a['y'] - margin
    ax2, ay2 = a['x'] + a['w'] + margin, a['y'] + a['h'] + margin
    bx1, by1 = b['x'], b['y']
    bx2, by2 = b['x'] + b['w'], b['y'] + b['h']
    return not (ax2 <= bx1 or bx2 <= ax1 or ay2 <= by1 or by2 <= ay1)


def _detect_face_box_mediapipe(
    rgb_bytes: bytes,
    sw: int,
    sh: int,
    root: Path,
) -> dict[str, Any] | None:
    """Optionally invoke .venv-cutout MediaPipe selfie segmenter on one in-memory RGB frame."""
    py = Path(os.environ.get('SADEQ_CUTOUT_PYTHON', str(root / '.venv-cutout/bin/python'))).expanduser()
    model = Path(os.environ.get('SADEQ_CUTOUT_MODEL', str(root / 'models/selfie_segmenter.tflite'))).expanduser()
    if not py.exists() or not model.exists():
        return None

    helper = (
        'import json, sys, numpy as np, mediapipe as mp\n'
        'w, h, model_path = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]\n'
        'raw = sys.stdin.buffer.read(w * h * 3)\n'
        'if len(raw) != w * h * 3: sys.exit(2)\n'
        'rgb = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).copy()\n'
        'opts = mp.tasks.vision.ImageSegmenterOptions(\n'
        '    base_options=mp.tasks.BaseOptions(model_asset_path=model_path),\n'
        '    running_mode=mp.tasks.vision.RunningMode.IMAGE,\n'
        '    output_category_mask=False, output_confidence_masks=True)\n'
        'with mp.tasks.vision.ImageSegmenter.create_from_options(opts) as seg:\n'
        '    res = seg.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))\n'
        '    masks = res.confidence_masks\n'
        '    mask = masks[1 if len(masks) > 1 else 0].numpy_view()\n'
        '    ys, xs = np.where(mask > 0.5)\n'
        '    if len(xs) < max(20, int(w * h * 0.02)):\n'
        '        print(json.dumps({"detected": False}))\n'
        '        sys.exit(0)\n'
        '    x0, x1 = float(xs.min()) / w, float(xs.max()) / w\n'
        '    y0, y1 = float(ys.min()) / h, float(ys.max()) / h\n'
        '    # Upper head/face region of foreground person mask\n'
        '    ph = max(0.08, y1 - y0)\n'
        '    pw = max(0.08, x1 - x0)\n'
        '    fh = min(0.32, max(0.14, ph * 0.36))\n'
        '    fw = min(0.42, max(0.18, pw * 0.58))\n'
        '    cx = max(fw * 0.5, min(1.0 - fw * 0.5, 0.5 * (x0 + x1)))\n'
        '    fy = max(0.02, y0)\n'
        '    print(json.dumps({"detected": True, "x": round(cx - fw/2, 4), "y": round(fy, 4),\n'
        '        "w": round(fw, 4), "h": round(fh, 4), "cx": round(cx, 4), "cy": round(fy + fh/2, 4),\n'
        '        "person_box": {"x": round(x0, 4), "y": round(y0, 4), "w": round(pw, 4), "h": round(ph, 4)}}))\n'
    )
    try:
        env = os.environ.copy()
        env['OMP_NUM_THREADS'] = '2'
        proc = subprocess.run(
            [str(py), '-c', helper, str(sw), str(sh), str(model)],
            input=rgb_bytes,
            capture_output=True,
            timeout=10,
            env=env,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        parsed = json.loads(proc.stdout.decode('utf-8', errors='replace').strip().splitlines()[-1])
        if parsed.get('detected'):
            parsed['source'] = 'mediapipe_selfie'
            return parsed
        return None
    except Exception:
        return None


def compute_safe_zones(
    face_box: dict[str, Any],
    width: int,
    height: int,
) -> dict[str, Any]:
    """Compute chest caption zone (y=56..70%, x<85%) and face-clear card placement zones."""
    is_portrait = height >= width
    x_right_limit = 0.84 if is_portrait else 0.94

    # Chest caption zone strictly anchored within y = 56..70% and x < 85% (for vertical platform UI clearance).
    caption_y = 0.56
    caption_h = 0.14
    caption_x = 0.06
    caption_w = round(x_right_limit - caption_x, 4)

    # If face dips slightly past 0.56, nudge caption downward inside the 56..70% chest band without exceeding 70%.
    face_bottom = float(face_box['y']) + float(face_box['h'])
    if face_bottom > caption_y and face_bottom < 0.62:
        caption_y = round(min(0.60, face_bottom + 0.01), 4)
        caption_h = round(0.70 - caption_y, 4)

    caption_zone = {
        'x': caption_x,
        'y': caption_y,
        'w': caption_w,
        'h': caption_h,
        'y_min_pct': round(caption_y * 100.0, 1),
        'y_max_pct': round((caption_y + caption_h) * 100.0, 1),
        'y_center_pct': round((caption_y + caption_h * 0.5) * 100.0, 1),
        'x_max_pct': round(x_right_limit * 100.0, 1),
    }

    # Build candidate card zones and keep only zones strictly clear of face_box.
    fx = float(face_box['x'])
    fy = float(face_box['y'])
    fw = float(face_box['w'])
    fh = float(face_box['h'])

    candidates: list[dict[str, Any]] = []
    # Top banner above face (when space exists above head)
    if fy >= 0.16:
        top_h = round(min(0.14, fy - 0.06), 4)
        if top_h >= 0.06:
            candidates.append({
                'name': 'top_banner',
                'x': 0.06,
                'y': 0.05,
                'w': round(x_right_limit - 0.06, 4),
                'h': top_h,
            })

    # Left panel clear of face
    if fx >= 0.28:
        candidates.append({
            'name': 'left_panel',
            'x': 0.05,
            'y': 0.16,
            'w': round(min(0.36, fx - 0.07), 4),
            'h': 0.36,
        })

    # Right panel clear of face (respecting portrait 85% right-rail clearance)
    right_space = x_right_limit - (fx + fw)
    if right_space >= 0.22:
        candidates.append({
            'name': 'right_panel',
            'x': round(fx + fw + 0.02, 4),
            'y': 0.16,
            'w': round(min(0.36, right_space - 0.02), 4),
            'h': 0.36,
        })

    # Lower chest / mid-lower card zone below face
    lower_y = round(max(0.50, face_bottom + 0.03), 4)
    if lower_y <= 0.62:
        candidates.append({
            'name': 'lower_chest',
            'x': 0.06,
            'y': lower_y,
            'w': round(x_right_limit - 0.06, 4),
            'h': round(min(0.18, 0.74 - lower_y), 4),
        })

    # Fallback lower-third card zone if everything above overlapped
    candidates.append({
        'name': 'bottom_callout',
        'x': 0.06,
        'y': 0.72 if not is_portrait else 0.58,
        'w': round(x_right_limit - 0.06, 4),
        'h': 0.12,
    })

    card_zones = [c for c in candidates if c['w'] >= 0.12 and c['h'] >= 0.06 and not _rects_overlap(c, face_box)]
    if not card_zones:
        # Guaranteed non-overlapping fallback strip below face or at top edge
        if face_bottom <= 0.82:
            card_zones.append({
                'name': 'below_face_fallback',
                'x': 0.06,
                'y': round(min(0.84, face_bottom + 0.02), 4),
                'w': round(x_right_limit - 0.06, 4),
                'h': round(max(0.08, min(0.14, 0.96 - (face_bottom + 0.02))), 4),
            })
        else:
            card_zones.append({
                'name': 'top_edge_fallback',
                'x': 0.06,
                'y': 0.02,
                'w': round(x_right_limit - 0.06, 4),
                'h': round(max(0.06, min(0.12, fy - 0.03)), 4),
            })

    return {
        'caption_chest': caption_zone,
        'card_zones': card_zones,
        'eye_line': {
            'x': round(float(face_box['cx']), 4),
            'y': round(fy + fh * 0.38, 4),
        },
        'right_ui_clearance_x_pct': round(x_right_limit * 100.0, 1),
    }


def _percentile_sorted(sorted_vals: Sequence[int], q: float) -> int:
    if not sorted_vals:
        return 0
    idx = int(round((len(sorted_vals) - 1) * q))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return int(sorted_vals[idx])


def analyze_visual_anchors(
    video_path: str | Path,
    sample_times: Sequence[float] | None = None,
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    use_mediapipe: bool = True,
) -> dict[str, Any]:
    """Sample footage light-points (p5 black, p95 white, warmth shift) and face-clear safe zones.

    Strictly read-only on `video_path` (streams FFmpeg RGB24 directly to memory via pipe).
    Uses optional MediaPipe via `.venv-cutout` if available; falls back cleanly to a center-upper
    face safe-box heuristic.
    """
    src = Path(video_path)
    if not src.exists():
        raise FileNotFoundError(f'Video file not found: {src}')

    ffmpeg_bin = _find_binary('ffmpeg', ffmpeg)
    ffprobe_bin = _find_binary('ffprobe', ffprobe)
    meta = _probe_video_display_geometry(src, ffprobe_bin)
    width = max(2, int(meta['width']))
    height = max(2, int(meta['height']))
    duration = float(meta['duration'])

    if sample_times is None:
        if duration <= 0.2:
            times = [0.0]
        else:
            count = 5 if duration >= 1.0 else max(1, min(3, int(math.ceil(duration * 3))))
            times = [
                round(duration * (0.10 + 0.80 * (i / float(max(1, count - 1)))), 3)
                for i in range(count)
            ] if count > 1 else [round(duration * 0.5, 3)]
    else:
        times = [max(0.0, min(max(0.0, duration - 0.01), float(t))) for t in sample_times]
        if not times:
            times = [0.0]

    # Deterministic small even-aligned RGB24 sample geometry (auto-rotated by FFmpeg).
    sw = min(320, max(16, (width // 2) * 2))
    sh = max(16, (int(round(height * sw / float(width))) // 2) * 2)
    expected_bytes = sw * sh * 3

    frames_raw: list[bytes] = []
    for t in times:
        cmd = [
            ffmpeg_bin,
            '-v', 'error',
            '-ss', f'{t:.3f}',
            '-i', str(src),
            '-frames:v', '1',
            '-vf', f'scale={sw}:{sh},setsar=1',
            '-f', 'rawvideo',
            '-pix_fmt', 'rgb24',
            'pipe:1',
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        if proc.returncode == 0 and len(proc.stdout) >= expected_bytes:
            frames_raw.append(proc.stdout[:expected_bytes])

    if not frames_raw:
        # Fallback retry at t=0 in case short clip seek overshot last keyframe.
        cmd = [
            ffmpeg_bin,
            '-v', 'error',
            '-i', str(src),
            '-frames:v', '1',
            '-vf', f'scale={sw}:{sh},setsar=1',
            '-f', 'rawvideo',
            '-pix_fmt', 'rgb24',
            'pipe:1',
        ]
        proc = subprocess.run(cmd, check=True, capture_output=True, timeout=30)
        if len(proc.stdout) < expected_bytes:
            raise ValueError(f'Failed to sample RGB frame from {src}')
        frames_raw.append(proc.stdout[:expected_bytes])

    if np is not None:
        stacked = np.stack(
            [np.frombuffer(buf, dtype=np.uint8).reshape(sh, sw, 3) for buf in frames_raw],
            axis=0,
        )
        flat = stacked.reshape(-1, 3)
        p5 = [int(round(v)) for v in np.percentile(flat, 5, axis=0)]
        p95 = [int(round(v)) for v in np.percentile(flat, 95, axis=0)]
        mean_rgb = flat.mean(axis=0)
        luma = 0.2126 * flat[:, 0] + 0.7152 * flat[:, 1] + 0.0722 * flat[:, 2]
        median_luma = float(np.median(luma))
        engine = 'ffmpeg+numpy'
    else:
        rs: list[int] = []
        gs: list[int] = []
        bs: list[int] = []
        lumas: list[float] = []
        # Stride-sample pixels if large so pure-Python sorting stays instant (<20ms)
        stride_px = max(1, (sw * sh * len(frames_raw)) // 12000)
        step = stride_px * 3
        for buf in frames_raw:
            for idx in range(0, len(buf) - 2, step):
                r, g, b = buf[idx], buf[idx + 1], buf[idx + 2]
                rs.append(r)
                gs.append(g)
                bs.append(b)
                lumas.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
        rs.sort()
        gs.sort()
        bs.sort()
        lumas.sort()
        p5 = [_percentile_sorted(rs, 0.05), _percentile_sorted(gs, 0.05), _percentile_sorted(bs, 0.05)]
        p95 = [_percentile_sorted(rs, 0.95), _percentile_sorted(gs, 0.95), _percentile_sorted(bs, 0.95)]
        mean_rgb = [sum(rs) / max(1, len(rs)), sum(gs) / max(1, len(gs)), sum(bs) / max(1, len(bs))]
        median_luma = lumas[len(lumas) // 2] if lumas else 0.0
        engine = 'ffmpeg+stdlib'

    # Warmth shift: positive = warm (red/amber > blue), negative = cool (blue > red), in [-1, 1]
    warmth_mean = (float(mean_rgb[0]) - float(mean_rgb[2])) / 255.0
    warmth_hi = (float(p95[0]) - float(p95[2])) / 255.0
    warmth_shift = round(max(-1.0, min(1.0, 0.65 * warmth_mean + 0.35 * warmth_hi)), 4)

    # Footage-integrated graphic white & lifted black floor (keeps crisp readability while avoiding #FFF/#000 clash)
    g_white = [
        max(220, min(252, int(round(244 + warmth_shift * 14)))),
        max(220, min(250, int(round(242 + warmth_shift * 4)))),
        max(212, min(252, int(round(240 - warmth_shift * 16)))),
    ]
    g_black = [
        max(10, min(36, int(round(16 + (p5[0] - 16) * 0.25)))),
        max(10, min(36, int(round(16 + (p5[1] - 16) * 0.25)))),
        max(10, min(36, int(round(16 + (p5[2] - 16) * 0.25)))),
    ]

    # Optional MediaPipe subject/face box via .venv-cutout, with clean fallback to center-upper heuristic.
    face_box: dict[str, Any] | None = None
    if use_mediapipe:
        mid_buf = frames_raw[len(frames_raw) // 2]
        face_box = _detect_face_box_mediapipe(mid_buf, sw, sh, Path(__file__).resolve().parent)

    if face_box is None:
        face_box = {
            'x': 0.34,
            'y': 0.16,
            'w': 0.32,
            'h': 0.28,
            'cx': 0.50,
            'cy': 0.30,
            'detected': False,
            'source': 'heuristic_center_upper',
        }

    safe_zones = compute_safe_zones(face_box, width, height)
    aspect = '9:16' if height > width else ('16:9' if width > height else '1:1')

    return {
        'width': width,
        'height': height,
        'aspect': aspect,
        'duration': round(duration, 3),
        'sample_times': times,
        'frames_sampled': len(frames_raw),
        'p5_black_rgb': p5,
        'p95_white_rgb': p95,
        'p5_black_hex': _rgb_to_hex(p5),
        'p95_white_hex': _rgb_to_hex(p95),
        'graphic_black_rgb': g_black,
        'graphic_white_rgb': g_white,
        'graphic_black_hex': _rgb_to_hex(g_black),
        'graphic_white_hex': _rgb_to_hex(g_white),
        'median_luma': round(median_luma, 2),
        'warmth_shift': warmth_shift,
        'face_box': face_box,
        'safe_zones': safe_zones,
        'engine': engine,
    }
