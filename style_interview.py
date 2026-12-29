#!/usr/bin/env python3
"""Sadeq Studio — 4-Question Quick Style Interview (`style_interview.py`).

Captures a creator's or brand's visual taste, hard bans, custom asset inventory
(fonts/music/SFX), and single-camera framing cadence in 4 crisp questions, then
compiles and pins the answers straight into `STYLE.md` & `LEARNINGS.md` via
`project_memory.py` + `memory_documents.py` so future videos never look like a
generic AI template.

Usage:
  python3 style_interview.py --questions
  python3 style_interview.py --project-dir /path/to/project_folder \
      --project-id proj123 --project-name "My Brand" \
      --liked "..." --banned "..." --assets "..." --pacing "..."
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import memory_documents as md
import project_memory as pm

INTERVIEW_QUESTIONS: list[dict[str, Any]] = [
    {
        'id': 'liked_references',
        'order': 1,
        'title_ar': 'الفيديوهات والإحساس اللي تحبه',
        'title_en': 'Videos & Visual Feel You Love',
        'question_ar': 'شنو الفيديوهات أو الحسابات اللي تحب طريقتها وإيقاعها بالمونتاج؟ (ناخذ منها الإحساس والرتم بس بدون تقليد القالب).',
        'question_en': 'Which videos or creators do you love for pacing and visual feel (to extract rhythm & feel without copying templates)?',
        'maps_to': 'style',
    },
    {
        'id': 'hard_bans',
        'order': 2,
        'title_ar': 'الخطوط الحمراء والممنوعات',
        'title_en': 'Hard Bans (What You Never Want)',
        'question_ar': 'شنو الشغلات اللي مستحيل تسويها بفيديوهاتك وتكرهها بالمونتاج؟ (مثلاً: ألوان نيون، انتقالات دائرية، وش متكرر، كابشن كاريوكي).',
        'question_en': 'What should the editor NEVER do in your videos (hard visual, motion, typography, or audio bans)?',
        'maps_to': 'avoid',
    },
    {
        'id': 'brand_assets',
        'order': 3,
        'title_ar': 'أصول هويتك الخاصة',
        'title_en': 'Your Custom Fonts, Palette, Music & SFX',
        'question_ar': 'شنو خطوطك المعتمدة، ألوانك الرئيسية، ونوع الموسيقى والساوند إفكتس اللي تمثّل شخصيتك؟',
        'question_en': 'What are your signature fonts, primary color palette, music mood, and Foley/SFX texture?',
        'maps_to': 'style',
    },
    {
        'id': 'framing_and_pacing',
        'order': 4,
        'title_ar': 'أسلوب الكلام وتوزيع الكادر',
        'title_en': 'Voice Tone, Framing & Visual Cadence',
        'question_ar': 'شنو نبرة الكلام (عراقي قريب، فصيح فخم، إنجليزي سريع) وتحب نبدّل وضعيات الكادر كل ثانيتين (تفريغ + نافذة PIP + إنفوجرافيك) لو هدوء تحريري؟',
        'question_en': 'What is your spoken voice tone, and do you prefer rapid ~2.3s posture shifts (Full Cutout + Breakout PIP + Bento) or calm editorial restraint?',
        'maps_to': 'voice',
    },
]


def get_style_interview_questions() -> list[dict[str, Any]]:
    """Return the 4 structured Arabic + English taste-interview questions."""
    return [dict(q) for q in INTERVIEW_QUESTIONS]


def compile_interview_overrides(answers: dict[str, Any]) -> dict[str, str]:
    """Compile interview answers into clean `project_memory` fields (`style`, `voice`, `avoid`, `notes`)."""
    if not isinstance(answers, dict):
        raise ValueError('answers must be a dict')

    liked = str(answers.get('liked_references') or answers.get('liked') or '').strip()
    banned = str(answers.get('hard_bans') or answers.get('banned') or '').strip()
    assets = str(answers.get('brand_assets') or answers.get('assets') or '').strip()
    pacing = str(answers.get('framing_and_pacing') or answers.get('pacing') or '').strip()

    style_parts: list[str] = []
    if liked:
        style_parts.append(f'المراجع والإحساس المطلوب: {liked}')
    if assets:
        style_parts.append(f'الأصول الخاصة (خطوط/ألوان/صوت): {assets}')
    if pacing:
        style_parts.append(f'توزيع الكادر والإيقاع: {pacing}')

    out: dict[str, str] = {}
    if style_parts:
        out['style'] = '\n'.join(style_parts)[:5800]
    if pacing:
        out['voice'] = pacing[:5800]
    if banned:
        out['avoid'] = banned[:5800]

    summary_lines = ['[مقابلة الذوق السريعة — Style Interview]']
    if liked:
        summary_lines.append(f'- المراجع المفضلة: {liked}')
    if banned:
        summary_lines.append(f'- ممنوعات قطعية: {banned}')
    if assets:
        summary_lines.append(f'- أصول الهوية: {assets}')
    if pacing:
        summary_lines.append(f'- الإيقاع ونبرة الكلام: {pacing}')
    if len(summary_lines) > 1:
        out['notes'] = '\n'.join(summary_lines)[:11500]
    return out


def apply_style_interview(
    project: dict[str, Any],
    answers: dict[str, Any],
    project_folder: str | Path | None = None,
) -> dict[str, Any]:
    """Pin compiled interview preferences onto a project and publish `STYLE.md` & `LEARNINGS.md`."""
    compiled = compile_interview_overrides(answers)
    overrides = dict(pm.memory(project).get('overrides', {}))
    pinned_keys: list[str] = []
    for k in ('style', 'voice', 'avoid'):
        if k in compiled:
            overrides[k] = compiled[k]
            pinned_keys.append(k)

    if pinned_keys:
        pm.pin(project, overrides)

    if 'notes' in compiled:
        existing_notes = str(pm.memory(project).get('notes') or '').strip()
        combined = f'{existing_notes}\n\n{compiled["notes"]}'.strip() if existing_notes else compiled['notes']
        pm.set_notes(project, combined[:11800], kind='user_notes')

    warnings: list[str] = []
    published_files: list[str] = []
    if project_folder is not None:
        folder = Path(project_folder).expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        project.setdefault('assets', [])
        project.setdefault('video_analyses', {})
        warnings = md.publish(project, folder)
        published_files = [str(folder / name) for name in ('PROJECT.md', 'STYLE.md', 'LEARNINGS.md') if (folder / name).is_file()]

    return {
        'ok': True,
        'pinned_fields': pinned_keys,
        'memory_revision': pm.memory(project)['revision'],
        'effective': pm.effective(project),
        'published_files': published_files,
        'warnings': warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Sadeq Studio 4-Question Quick Style Interview')
    parser.add_argument('--questions', action='store_true', help='Print the 4 structured Arabic/English interview questions as JSON')
    parser.add_argument('--project-dir', type=Path, help='Project folder where PROJECT.md / STYLE.md / LEARNINGS.md will be written')
    parser.add_argument('--project-id', default='interview-project')
    parser.add_argument('--project-name', default='مشروع جديد')
    parser.add_argument('--liked', default='', help='Answer 1: loved video styles & pacing references')
    parser.add_argument('--banned', default='', help='Answer 2: hard bans / things to never do')
    parser.add_argument('--assets', default='', help='Answer 3: custom fonts, palette, music & SFX')
    parser.add_argument('--pacing', default='', help='Answer 4: voice tone, framing & cadence')
    args = parser.parse_args(argv)

    if args.questions or not any([args.liked, args.banned, args.assets, args.pacing]):
        print(json.dumps({'schema_version': 'sadeq.style_interview.v1', 'questions': get_style_interview_questions()}, ensure_ascii=False, indent=2))
        return 0

    project: dict[str, Any] = {'id': args.project_id, 'name': args.project_name, 'assets': [], 'video_analyses': {}}
    result = apply_style_interview(
        project,
        {
            'liked_references': args.liked,
            'hard_bans': args.banned,
            'brand_assets': args.assets,
            'framing_and_pacing': args.pacing,
        },
        project_folder=args.project_dir,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
