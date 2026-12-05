---
name: voice-reference-review
description: Inspect authorized local speech recordings, prepare traceable voice-cloning references, and compare generated speech with the user's own voice. Use for voice-reference selection and Iraqi voice quality review.
---

# Local voice reference review

Resolve the user's intended recording folder and speaker from their instructions. A folder of recordings is not evidence that every speaker is the user. Respect explicit self-voice authorization without asking for it repeatedly. Preserve original media and keep recordings, transcripts, profiles, and model artifacts outside public repositories.

State which evidence is available: direct audio listening, local ASR, signal measurements, or speaker-embedding comparison. A text transcript, waveform, or embedding score does not establish natural accent, emotional delivery, or an exact speaker match. This skill does not itself add audio perception to the assistant. If no audio-understanding tool is available, say so; prepare playable original/generated pairs for user listening and mark acoustic judgments unverified.

## Full-library preparation

Run `scripts/audit_library.py --root PATH --out PRIVATE_DIR --only-ugc` when only UGC subfolders were selected. Omit `--only-ugc` for an explicitly selected audio library. Use a Python environment with mlx-whisper, silero-vad, torch and numpy, plus ffmpeg/ffprobe on PATH. Pass `--model` a verified local MLX Whisper snapshot. The helper scans all matching local media, reads all audio, detects speech, saves source-time draft transcripts and measured levels, and resumes only unchanged completed files. No network calls or voice synthesis occur. Inspect audit-summary.json: completed, failed, no-audio, no-speech and pending counts are separate.

Select connected speech with a complete thought, no known overlapping speaker or music, and adequate level without clipping. Do not splice fragments into a claimed original utterance. Extract a new reference file with its original source/time range and checksum. Retain unprocessed audio; denoising or separation may damage voice identity, so compare processed and original copies before use. Do not infer absence of music or other speakers from VAD alone.

## Voice generation and comparison

Use the user's selected local VoiceStudio provider. Inspect its current API/engine capabilities and discover real profile IDs. Create a reference-based profile only from the authorized speaker's chosen recording, with its matching transcript; unresolved ASR words remain uncertain. Preserve existing profiles. Produce short new-text trials in a separate private directory, not in a live video timeline unless asked.

Call this reference-conditioned cloning, not fine-tuning or a model trained on all imported clips. Fine-tuning requires a separate dataset, actual optimizer run, checkpoint, and held-out evaluation. Compare new generated sentences against the source for wording, voice similarity, Iraqi pronunciation, pauses, clipping and repeated/omitted words; ASR checks wording only. Keep accepted/rejected user feedback attached to the profile. Never describe an unlistened sample as verified Iraqi or a perfect copy.

## Optional local acoustic comparison

`scripts/compare_voices.py --reference REAL_FILE` (repeat) `--candidate GENERATED_FILE` (repeat) `--output PRIVATE_JSON` runs Resemblyzer on actual audio, not transcript text. Use independent real clips where possible, and keep same-reference scores separate from held-out scores. A cosine is not a percentage of identity, not an Iraqi-accent score, and not a substitute for listening. This encoder is strongest on English, so treat Arabic comparisons as exploratory.

Optionally, keep auxiliary packages in a separate local directory (for example `~/.local/share/sadeq-studio-voice-tools/python`); set PYTHONPATH to that directory and use the installed VoiceStudio Python (torch/librosa), without changing the service environment. Verify the packages exist before running. Source: https://github.com/resemble-ai/Resemblyzer .

## VoxCPM2 reference modes

Inspect the installed mlx-audio VoxCPM2 `generate` method before relying on a saved reference transcript. In the version tested on 2026-11-09, `ref_audio` activates reference cloning; `ref_text` is accepted but does not activate continuation. Continuation requires explicit `prompt_audio` and `prompt_text`; combining these with `ref_audio` is a separate mode. The current VoiceStudio MLX adapter forwards ref_audio/ref_text, so an ordinary saved profile is not evidence that continuation was used. Compare both modes with the same new text/seed and retain the exact reference range, transcript confidence, and generated files. Do not switch the live provider's behavior globally based on an unlistened trial.

For actual fine-tuning, record optimizer steps and checkpoint paths. A config, downloaded base model, or two agreeing ASR passes are not a trained voice. ASR agreement can still repeat the same Iraqi word errors. Preserve automatic-label status, remove duplicated takes from evaluation, and keep whole recordings in a single split. A small technical smoke test does not establish improved voice quality.
