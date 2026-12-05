"""Local Silero VAD + MLX Whisper + acoustic prosody & opt-in commercial-safe CTC alignment.

Reads full audio locally; keeps timecodes in source seconds; source media stays strictly read-only.
"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import prosody_align


def write(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


def clean_segments(raw, offset, duration, intervals):
    accepted = []
    uncertain = []
    for seg in raw:
        text = seg.get('text', '').strip()
        start = max(0, float(seg['start']) + offset)
        end = min(duration, float(seg['end']) + offset)
        if not text or not math.isfinite(start + end) or end <= start:
            continue
        overlap = sum(max(0, min(end, b) - max(start, a)) for a, b in intervals)
        bad = (
            float(seg.get('no_speech_prob', 0)) > 0.6
            or float(seg.get('avg_logprob', 0)) < -1
            or float(seg.get('compression_ratio', 0)) > 2.4
            or overlap < min(0.15, (end - start) * 0.2)
        )
        item = {
            'start': round(start, 3),
            'end': round(end, 3),
            'text': text,
            'words': [],
            'needs_review': True,
        }
        item['asr_quality'] = {
            k: float(seg[k])
            for k in ['avg_logprob', 'no_speech_prob', 'compression_ratio']
            if k in seg and math.isfinite(float(seg[k]))
        }
        if bad:
            uncertain.append({
                **item,
                'reason': 'ضعف دليل الكلام أو نتيجة التفريغ؛ ما نعتمد النص كحقيقة',
            })
            continue
        for w in seg.get('words', []):
            a = max(start, float(w['start']) + offset)
            b = min(end, float(w['end']) + offset)
            if b > a:
                word = {'start': round(a, 3), 'end': round(b, 3), 'text': w['word'].strip()}
                if w.get('probability') is not None and math.isfinite(float(w['probability'])):
                    word['asr_probability'] = float(w['probability'])
                item['words'].append(word)
        accepted.append(item)
    return accepted, uncertain


def find_lowest_energy_split(
    audio,
    sr,
    search_start,
    search_end,
    valley_ms=100.0,
    hop_ms=10.0,
):
    """Find the quietest pause/breath valley in [search_start, search_end] to avoid mid-word cuts."""
    if audio is None or sr <= 0 or search_end <= search_start:
        return 0.5 * (search_start + search_end)

    n = len(audio)
    s0 = max(0, min(n, int(round(search_start * sr))))
    s1 = max(s0, min(n, int(round(search_end * sr))))
    if s1 - s0 < max(16, int(round(sr * 0.02))):
        return 0.5 * (search_start + search_end)

    win = max(16, int(round(sr * (valley_ms / 1000.0))))
    hop = max(8, int(round(sr * (hop_ms / 1000.0))))
    region_len = s1 - s0
    if region_len <= win:
        return 0.5 * (search_start + search_end)

    np_mod = prosody_align.np
    if np_mod is not None:
        seg = np_mod.asarray(audio[s0:s1], dtype=np_mod.float32)
        sq = seg * seg
        cs = np_mod.concatenate([np_mod.zeros(1, dtype=np_mod.float64), np_mod.cumsum(sq, dtype=np_mod.float64)])
        starts = np_mod.arange(0, region_len - win + 1, hop)
        energies = (cs[starts + win] - cs[starts]) / float(win)
        min_e = float(energies.min())
        # Among near-tied silence valleys (within +15% of minimum energy), pick the center of the widest flat pause
        # closest to the center of the search range.
        tol = max(min_e * 1.15, min_e + 1e-8)
        candidates = np_mod.nonzero(energies <= tol)[0]
        if len(candidates) == 0:
            best_pos = int(np_mod.argmin(energies))
        else:
            # Find longest contiguous run of quiet frames (true pause/breath)
            best_run_start = int(candidates[0])
            best_run_end = int(candidates[0])
            cur_start = int(candidates[0])
            cur_prev = int(candidates[0])
            for c in candidates[1:]:
                ci = int(c)
                if ci == cur_prev + 1:
                    cur_prev = ci
                else:
                    if (cur_prev - cur_start) > (best_run_end - best_run_start):
                        best_run_start, best_run_end = cur_start, cur_prev
                    cur_start = cur_prev = ci
            if (cur_prev - cur_start) > (best_run_end - best_run_start):
                best_run_start, best_run_end = cur_start, cur_prev
            best_pos = (best_run_start + best_run_end) // 2
        best_sample = s0 + int(starts[best_pos]) + win // 2
        return best_sample / float(sr)

    # Pure-Python stdlib fallback (identical sliding-window mean-square energy logic)
    cs_list = [0.0]
    acc = 0.0
    for idx in range(s0, s1):
        v = float(audio[idx])
        acc += v * v
        cs_list.append(acc)
    starts_list = list(range(0, region_len - win + 1, hop))
    energies_list = [(cs_list[st + win] - cs_list[st]) / float(win) for st in starts_list]
    min_e = min(energies_list)
    tol = max(min_e * 1.15, min_e + 1e-8)
    cands = [i for i, e in enumerate(energies_list) if e <= tol]
    if not cands:
        best_pos = energies_list.index(min_e)
    else:
        best_run_start = best_run_end = cur_start = cur_prev = cands[0]
        for ci in cands[1:]:
            if ci == cur_prev + 1:
                cur_prev = ci
            else:
                if (cur_prev - cur_start) > (best_run_end - best_run_start):
                    best_run_start, best_run_end = cur_start, cur_prev
                cur_start = cur_prev = ci
        if (cur_prev - cur_start) > (best_run_end - best_run_start):
            best_run_start, best_run_end = cur_start, cur_prev
        best_pos = (best_run_start + best_run_end) // 2
    best_sample = s0 + starts_list[best_pos] + win // 2
    return best_sample / float(sr)


def build_vad_windows(
    intervals,
    duration,
    audio=None,
    sr=16000,
    max_window_sec=28.0,
    target_window_sec=25.0,
    merge_gap_sec=1.0,
    pad_sec=0.2,
    min_split_sec=12.0,
    search_radius_sec=4.0,
):
    """Build Whisper transcription windows aligned to Silero VAD pauses instead of hard mid-word 25s cuts.

    - Splits individual overlong intervals (> max_window_sec) at the lowest-energy pause valley inside
      [target - search_radius, max_window] when `audio` is supplied (safe max-duration fallback otherwise).
    - Groups adjacent VAD intervals up to `max_window_sec` when separated by <= `merge_gap_sec`.
    - Clamps window padding to half the inter-window VAD pause so adjacent windows never bleed into
      neighboring spoken words.
    """
    dur = max(0.0, float(duration))
    if not intervals or dur <= 0.0:
        return []

    # 1. Sanitize & sort VAD intervals
    cleaned = []
    for lo, hi in intervals:
        a = max(0.0, min(dur, float(lo)))
        b = max(0.0, min(dur, float(hi)))
        if b > a:
            cleaned.append((a, b))
    if not cleaned:
        return []
    cleaned.sort(key=lambda pair: (pair[0], pair[1]))

    # 2. Break any single continuous interval exceeding max_window_sec at a natural low-energy pause
    max_w = max(2.0, float(max_window_sec))
    target_w = max(1.0, min(max_w, float(target_window_sec)))
    pieces = []
    for lo, hi in cleaned:
        cur = lo
        while hi - cur > max_w:
            if audio is not None:
                s_lo = max(cur + min(min_split_sec, max_w * 0.5), cur + target_w - search_radius_sec)
                s_hi = min(hi - 0.5, cur + max_w)
                if s_hi > s_lo:
                    split_t = find_lowest_energy_split(audio, sr, s_lo, s_hi)
                else:
                    split_t = cur + target_w
            else:
                split_t = cur + target_w
            # Enforce strict forward progress within [cur + 1.0, hi]
            split_t = max(cur + 1.0, min(hi, min(cur + max_w, split_t)))
            pieces.append((cur, split_t))
            cur = split_t
        if hi > cur:
            pieces.append((cur, hi))

    # 3. Group pieces at VAD pauses up to max_window_sec
    groups = []
    ga, gb = pieces[0]
    for lo, hi in pieces[1:]:
        if lo - gb <= merge_gap_sec and hi - ga <= max_w:
            gb = max(gb, hi)
        else:
            groups.append((ga, gb))
            ga, gb = lo, hi
    groups.append((ga, gb))

    # 4. Apply pause-safe padding (never crossing midpoint of the VAD silence between adjacent windows)
    windows = []
    for idx, (a, b) in enumerate(groups):
        if idx == 0:
            left_pad = min(pad_sec, a)
        else:
            prev_gap = max(0.0, a - groups[idx - 1][1])
            left_pad = min(pad_sec, prev_gap * 0.5)

        if idx == len(groups) - 1:
            right_pad = min(pad_sec, max(0.0, dur - b))
        else:
            next_gap = max(0.0, groups[idx + 1][0] - b)
            right_pad = min(pad_sec, next_gap * 0.5)

        w_start = round(max(0.0, a - left_pad), 3)
        w_end = round(min(dur, b + right_pad), 3)
        if windows and w_start < windows[-1][1]:
            w_start = windows[-1][1]
        if w_end > w_start:
            windows.append((w_start, w_end))
    return windows


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Local Silero VAD + MLX Whisper + prosody & opt-in commercial-safe CTC alignment.'
    )
    parser.add_argument('src', help='Path to read-only source media file.')
    parser.add_argument('folder', help='Local cache directory for transcript output.')
    parser.add_argument(
        '--initial-prompt',
        default=None,
        help='Optional brand names + Iraqi dialect vocabulary bias for MLX Whisper.',
    )
    parser.add_argument(
        '--force-align',
        action='store_true',
        help='Run optional Stage-2 commercial-safe Apache-2.0 CTC forced alignment when local weights exist.',
    )
    parser.add_argument(
        '--align-language',
        default='auto',
        help='Language hint for Stage-2 alignment (auto, ar, en).',
    )
    parser.add_argument(
        '--align-model',
        default=None,
        help='Optional explicit commercial-safe CTC model ID (Apache-2.0 only; MMS/CC-BY-NC rejected).',
    )
    parser.add_argument(
        '--data-dir',
        default=None,
        help='Local SADEQ_DATA_DIR root containing cached <data_dir>/models/ weights.',
    )
    return parser.parse_args(argv)


def enrich_transcript_with_prosody(
    result,
    audio,
    sr=16000,
    *,
    force_align=False,
    align_language='auto',
    align_model=None,
    data_dir=None,
    audio_path=None,
):
    """Attach optional Stage-2 CTC alignment and automatic local prosody metadata onto transcript result."""
    segments = result.get('segments') or []
    result['text'] = ' '.join(s.get('text', '').strip() for s in segments if s.get('text', '').strip())
    if not segments:
        result['prosody'] = {
            'prosody_summary': {
                'word_count': 0,
                'duration_sec': round(float(result.get('duration') or 0.0), 3),
                'mean_emphasis': 0.0,
                'max_emphasis': 0.0,
                'micro_breath_count': 0,
                'clause_boundary_count': 0,
                'dead_air_count': 0,
                'engine': 'numpy' if prosody_align.np is not None else 'stdlib',
            },
            'emphasis_words': [],
            'gaps': [],
            'annotated_transcript': '',
        }
        return result

    # Flatten words while keeping segment/word indices for exact write-back
    flat_words = []
    word_refs = []
    for si, seg in enumerate(segments):
        for wi, w in enumerate(seg.get('words') or []):
            flat_words.append(w)
            word_refs.append((si, wi))

    # Optional Stage-2 CTC forced alignment
    if force_align and flat_words:
        lang = (align_language or 'auto').strip().lower()
        if lang == 'auto':
            detected = str(result.get('language') or '').strip().lower()
            lang = 'en' if detected.startswith('en') else 'ar'
        align_source = audio_path if audio_path is not None else audio
        align_out = prosody_align.align_words_ctc(
            align_source,
            flat_words,
            data_dir=data_dir,
            language=lang,
            model_id=align_model,
            sr=sr,
        )
        result['alignment'] = {
            'aligned': bool(align_out.get('aligned', False)),
            'model_id': align_out.get('model_id'),
            'license': align_out.get('license'),
            'reason': align_out.get('reason'),
            'notices': align_out.get('notices', list(prosody_align.ALIGNER_DEPENDENCY_NOTICES)),
        }
        if align_out.get('aligned'):
            aligned_words = align_out.get('words') or []
            for (si, wi), aw in zip(word_refs, aligned_words):
                seg = segments[si]
                target = seg['words'][wi]
                # Preserve display text strictly while updating timing + confidence + needs_review
                target['start'] = aw['start']
                target['end'] = aw['end']
                target['confidence'] = aw.get('confidence')
                target['needs_review'] = aw.get('needs_review', True)
                if aw.get('clitic_preserved'):
                    target['clitic_preserved'] = True
                # Keep segment bounds covering its aligned words (preserves speech_edit invariant)
                if target['start'] < seg['start']:
                    seg['start'] = target['start']
                if target['end'] > seg['end']:
                    seg['end'] = target['end']
            flat_words = [segments[si]['words'][wi] for si, wi in word_refs]

    # Automatic local acoustic prosody extraction (pure NumPy / stdlib fallback)
    if flat_words:
        pros = prosody_align.extract_prosody(audio, flat_words, sr=sr)
        for (si, wi), pw in zip(word_refs, pros['words']):
            target = segments[si]['words'][wi]
            target['emphasis'] = pw['emphasis']
            target['pause_after'] = pw['pause_after']
            target['gap_type'] = pw['gap_type']
            target['is_emphasis'] = pw['is_emphasis']
        for si, seg in enumerate(segments):
            sw = seg.get('words') or []
            if sw:
                seg['emphasis'] = round(max(float(w.get('emphasis', 0.0)) for w in sw), 3)
                seg['pause_after'] = round(float(sw[-1].get('pause_after', 0.0)), 3)
                seg['gap_type'] = sw[-1].get('gap_type', 'continuous')
            else:
                next_gap = (
                    max(0.0, float(segments[si + 1]['start']) - float(seg['end']))
                    if si < len(segments) - 1
                    else 0.0
                )
                seg['emphasis'] = 0.0
                seg['pause_after'] = round(next_gap, 3)
                seg['gap_type'] = prosody_align.classify_pause(next_gap)['gap_type']
        annotated = prosody_align.format_prosody_transcript(segments, pros['words'])
    else:
        seg_units = [
            {'start': s['start'], 'end': s['end'], 'text': s['text']}
            for s in segments
        ]
        pros = prosody_align.extract_prosody(audio, seg_units, sr=sr)
        for seg, ps in zip(segments, pros['words']):
            seg['emphasis'] = ps['emphasis']
            seg['pause_after'] = ps['pause_after']
            seg['gap_type'] = ps['gap_type']
        annotated = prosody_align.format_prosody_transcript(segments)

    result['prosody'] = {
        'prosody_summary': pros['summary'],
        'emphasis_words': pros['emphasis_words'],
        'gaps': pros['gaps'],
        'annotated_transcript': annotated,
    }
    return result


def main(argv=None):
    import numpy as np
    import torch
    from silero_vad import get_speech_timestamps, load_silero_vad

    args = parse_args(argv)
    src = args.src
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    pcm = folder / 'audio.f32'
    progress = folder / 'speech-progress.json'
    output = folder / 'transcript.json'

    initial_prompt = args.initial_prompt
    if initial_prompt is None:
        env_prompt = os.environ.get('SADEQ_ASR_INITIAL_PROMPT', '').strip()
        initial_prompt = env_prompt or None
    elif not initial_prompt.strip():
        initial_prompt = None
    else:
        initial_prompt = initial_prompt.strip()

    data_dir = args.data_dir or os.environ.get('SADEQ_DATA_DIR') or str(folder.parent)

    torch.set_num_threads(1)
    write(progress, {'message': 'أستخرج الصوت الكامل محلياً…'})
    try:
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-i', src, '-vn', '-ac', '1', '-ar', '16000', '-f', 'f32le', '-y', str(pcm)],
            check=True,
            capture_output=True,
        )
        if pcm.stat().st_size == 0:
            raise ValueError('مسار الصوت فارغ')
        x = np.memmap(pcm, dtype=np.float32, mode='r')
        duration = len(x) / 16000
        # VAD examines the full soundtrack in bounded 5-minute blocks, breaking long speech at pauses.
        vad = load_silero_vad()
        intervals = []
        for start in range(0, len(x), 16000 * 300):
            write(progress, {'message': f'أفحص وجود الكلام: {start/16000:.0f} / {duration:.0f} ثانية'})
            speech_stamps = get_speech_timestamps(
                torch.from_numpy(np.array(x[start : start + 16000 * 300])),
                vad,
                sampling_rate=16000,
                threshold=0.5,
                min_speech_duration_ms=250,
                max_speech_duration_s=28,
                min_silence_at_max_speech=98,
                use_max_poss_sil_at_max_speech=True,
                speech_pad_ms=120,
            )
            for s in speech_stamps:
                intervals.append(((start + s['start']) / 16000, (start + s['end']) / 16000))
        result = {
            'status': 'no_speech_detected',
            'segments': [],
            'uncertain': [],
            'engine': 'Silero VAD + MLX Whisper large-v3-turbo',
            'reviewed': False,
            'duration': duration,
            'speech_intervals': intervals,
            'coverage': 'full_audio',
            'language': None,
        }
        if intervals:
            import mlx_whisper

            # Never fetch a model or send audio remotely from the worker.
            base = Path.home() / '.cache/huggingface/hub/models--mlx-community--whisper-large-v3-turbo/snapshots'
            models = [p for p in base.glob('*') if (p / 'weights.safetensors').exists()]
            model = os.environ.get('SADEQ_ASR_MODEL') or (str(models[-1]) if models else None)
            if not model or not Path(model).exists():
                raise ValueError('موديل الكلام المحلي مو موجود؛ شغّل setup-transcription.command')

            windows = build_vad_windows(intervals, duration, audio=x, sr=16000)
            transcribe_kwargs = {
                'path_or_hf_repo': model,
                'word_timestamps': True,
                'condition_on_previous_text': False,
                'temperature': 0.0,
                'no_speech_threshold': 0.6,
                'hallucination_silence_threshold': 2,
            }
            if initial_prompt:
                transcribe_kwargs['initial_prompt'] = initial_prompt

            for i, (a, b) in enumerate(windows):
                write(progress, {'message': f'أفرّغ الكلام: {i+1} / {len(windows)} · {a:.0f} ثانية'})
                raw = mlx_whisper.transcribe(
                    np.array(x[int(a * 16000) : int(b * 16000)]),
                    **transcribe_kwargs,
                )
                good, bad = clean_segments(raw.get('segments', []), a, duration, intervals)
                result['segments'] += good
                result['uncertain'] += bad
                result['language'] = raw.get('language')
                # Partial checkpoints are inspectable, never mistaken for a complete transcript.
                write(folder / 'transcript-partial.json', {**result, 'status': 'partial'})
            result['segments'].sort(key=lambda s: s['start'])
            result['status'] = 'transcribed' if result['segments'] else 'speech_uncertain'

        # Enrich with local acoustic prosody (and opt-in Stage-2 commercial-safe CTC alignment) while PCM exists.
        if result['segments']:
            write(progress, {'message': 'أحلّل نبرة الكلام والوقفات محلياً…'})
            enrich_transcript_with_prosody(
                result,
                x,
                sr=16000,
                force_align=args.force_align,
                align_language=args.align_language,
                align_model=args.align_model,
                data_dir=data_dir,
                audio_path=pcm,
            )
        write(output, result)
    finally:
        if pcm.exists():
            pcm.unlink()


if __name__ == '__main__':
    main()
