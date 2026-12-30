"""Contextual Iraqi Dialect ASR Post-Corrector & Prosody Voiceover Director.

Pure Python 3.13 stdlib module (<5ms per transcript) for Sadeq Studio v0.29.0:
1. Restores Iraqi phonemes (چ/گ/پ), colloquial orthography, studio terms, and
   Iraq e-commerce/COD vocabulary while strictly preserving word timestamps and
   Arabic ligatures, plus bounded Levenshtein snapping to project terms.
2. Directs Iraqi Arabic scripts into rhetorical clauses with ElevenLabs v3/v4 &
   VoxCPM2 controls, natural micro-breath pauses (180-340ms), and FFmpeg filters.
"""
from __future__ import annotations

import copy, re
from pathlib import Path
from typing import Any

VERSION = "iraqi-asr-prosody-0.29.0"

# 180 curated Whisper/Arabic ASR Iraqi confusion mappings organized by category
IRAQI_LEXICON_CATEGORIES: dict[str, dict[str, str]] = {
    "iraqi_phonemes_ch": {
        "هيجي": "هيچي", "هيكي": "هيچي", "هيجى": "هيچي", "هيكى": "هيچي", "هيجه": "هيچي", "هيج": "هيچ", "هيك": "هيچ", "جان": "چان", "جانت": "چانت",
        "جانوا": "چانوا", "جانو": "چانوا", "جثير": "چثير", "جبير": "چبير", "جبيرة": "چبيرة", "جذب": "چذب", "جذاب": "چذاب", "باجر": "باچر", "شلونج": "شلونچ",
        "شبيج": "شبيچ", "وياج": "وياچ", "احجي": "أحچي", "أحجي": "أحچي", "يحجي": "يحچي", "تحجي": "تحچي", "نحجي": "نحچي", "حجي": "حچي", "حجيت": "حچيت",
    },
    "iraqi_phonemes_g_p": {
        "شكد": "شگد", "شقد": "شگد", "اشكد": "شگد", "اشقد": "شگد", "كبل": "گبل", "كلي": "گلي", "كولي": "گلي", "كال": "گال", "كالت": "گالت", "كالوا": "گالوا", "كالو": "گالوا",
        "يكول": "يگول", "يكولون": "يگولون", "تكول": "تگول", "اكول": "أگول", "أكول": "أگول", "نكول": "نگول", "كاعد": "گاعد", "كاعدة": "گاعدة", "كاعدين": "گاعدين",
        "كدام": "گدام", "كدامك": "گدامك", "كدامي": "گدامي", "كدامكم": "گدامكم", "وكف": "وگف", "وكفت": "وگفت", "اوكف": "أوگف", "أوكف": "أوگف", "يوكف": "يوگف",
        "تكدر": "تگدر", "اكدر": "أگدر", "أكدر": "أگدر", "يكدر": "يگدر", "نكدر": "نگدر", "ميكدر": "ميگدر", "متكدر": "متگدر", "كلبي": "گلبي", "لكيت": "لگيت", "لكينا": "لگينا",
        "اكعد": "أگعد", "يكعد": "يگعد", "كعدت": "گعدت", "كصيت": "گصيت", "يكص": "يگص", "بالكوة": "بالگوة", "ثكيل": "ثگيل", "ثكيلة": "ثگيلة", "فوك": "فوگ",
        "وكع": "وگع", "وكعت": "وگعت", "يوكع": "يوگع", "كاع": "گاع", "باكيت": "پاكيت", "بايسكل": "پايسكل", "بانزين": "پانزين",
    },
    "iraqi_colloquial": {
        "على مود": "علمود", "عالمود": "علمود", "ع مود": "علمود", "على مودك": "علمودك", "هسا": "هسه", "هسة": "هسه", "هسّة": "هسه", "كولش": "كلش", "كلّش": "كلش",
        "فدوه": "فدوة", "فدوا": "فدوة", "اشلون": "شلون", "ايش لون": "شلون", "شو لون": "شلون", "اشنو": "شنو", "ايش نو": "شنو", "لايش": "ليش", "خووش": "خوش",
        "اتريد": "تريد", "ترید": "تريد", "مايصير": "ميصير", "ما يصير": "ميصير", "مي صير": "ميصير", "دا يسوي": "ديسوي", "دايسوي": "ديسوي",
        "دا يشتغل": "ديشتغل", "دايشتغل": "ديشتغل", "ما كو": "ماكو", "ماكوا": "ماكو", "اكو": "أكو", "شويه": "شوية", "هوايا": "هواية", "شوقت": "شوكت", "عدنة": "عدنا", "موزين": "مو زين",
    },
    "studio_production": {
        "منتاج": "مونتاج", "مونتاژ": "مونتاج", "مونطاج": "مونتاج", "تايم لاين": "تايملاين", "تايملين": "تايملاين", "تيملاين": "تايملاين", "فرمات": "فريمات",
        "افريمات": "فريمات", "فريماث": "فريمات", "ماشن": "موشن", "مووشن": "موشن", "بريميير": "بريمير", "برمير": "بريمير", "بريمر": "بريمير",
        "صادق ستديو": "صادق ستوديو", "صادق استوديو": "صادق ستوديو", "صادق استديو": "صادق ستوديو", "الذكاء الإصطناعي": "الذكاء الاصطناعي",
        "ذكاء إصطناعي": "ذكاء اصطناعي", "فويس اوفر": "فويس أوفر", "ترانزشن": "ترانزيشن", "رندر": "ريندر",
    },
    "iraq_commerce_cod": {
        "ترافيرتين": "ترافرتين", "ترافرتن": "ترافرتين", "ترافنتين": "ترافرتين", "فلر": "فيلر", "فيلار": "فيلر", "بوتكس": "بوتوكس", "بوطوكس": "بوتوكس",
        "بايجات": "بيجات", "بيدجات": "بيجات", "بيجأت": "بيجات", "استورات": "ستورات", "سطورات": "ستورات", "الدفع عند الإستلام": "الدفع عند الاستلام",
        "كاش عند الإستلام": "كاش عند الاستلام", "كاش اون دليفري": "الدفع عند الاستلام", "كاش أون دليفري": "الدفع عند الاستلام", "توصييل": "توصيل",
        "التوصييل": "التوصيل", "دلفري": "دليفري", "بوربانك": "باوربانك", "باور بنك": "باوربانك", "بروجيكتور": "بروجكتر", "برجكتر": "بروجكتر", "على بابا": "علي بابا", "جمله": "جملة",
    },
    "iraq_geography": {
        "بغدات": "بغداد", "بقداد": "بغداد", "البصره": "البصرة", "بصره": "البصرة", "اربيل": "أربيل", "إربيل": "أربيل", "اربل": "أربيل", "النجف الاشرف": "النجف الأشرف",
        "كربلا": "كربلاء", "كربلة": "كربلاء", "السليمانيه": "السليمانية", "الانبار": "الأنبار", "الديوانيه": "الديوانية", "الكراده": "الكرادة", "الاعظميه": "الأعظمية", "الكاظميه": "الكاظمية",
    },
}
IRAQI_LEXICON_RULES: dict[str, str] = {s: d for cat in IRAQI_LEXICON_CATEGORIES.values() for s, d in cat.items()}
_RULE_CATEGORY: dict[str, str] = {s: cname for cname, cat in IRAQI_LEXICON_CATEGORIES.items() for s in cat}

_PROPER_NAME_PREFIXES = frozenset(
    "أستاذ استاذ الأستاذ الاستاذ دكتور الدكتور دكتورة الدكتورة شيخ الشيخ سيد السيد السيدة "
    "أخ الأخ الاخ عمو خالو أبو ابو أم ام اسم اسمه اسمها اسمي مستر مدام المصمم المخرج الفنان اللاعب صديقي العميل الزبون بن آل".split()
)
_CHAN_FORMS = frozenset(("جان", "جانت", "جانوا", "جانو"))
_CANONICAL_MARKERS = frozenset(
    "هيچي هيچ چان چانت چانوا شگد گبل گلي يگول يگولون گاعد گدام وگف خوش شلون شنو ليش علمود هسه كلش فدوة "
    "تگدر تريد ميصير ديسوي ماكو أكو مونتاج تايملاين فريمات موشن ترافرتين فيلر بوتوكس بيجات ستورات توصيل بريمير بغداد البصرة أربيل".split()
)
_STOPWORDS = frozenset(
    "في من على إلى الى عن مع هذا هذه ذلك تلك التي الذي الذين كان كانت يكون المشروع المعرفة الحقول المصادر المستخدم "
    "المحفوظة التفريغ الألوان الإيقاع الفيديو الستايل نسخة ملف تعديل ملاحظات بيانات قواعد مراجع الأفكار الكلام اليوم الوقت "
    "الناس الشغل العميل المكان المهم الموضوع العراق the and for with from this that style project notes".split()
)
_PREFIXES = ("وال", "بال", "فال", "لل", "ال", "و", "ف", "ب", "ل")
_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_PUNCT_SPLIT_RE = re.compile(r"^([^\w\u064b-\u065f\u0670\u0640]*)(.*?)([^\w\u064b-\u065f\u0670\u0640]*)$", re.S)
_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_PERSIAN_LEAK_RE = re.compile(r"[یک]")
_TOKEN_RE = re.compile(r"\S+")
_WORD_EXTRACT_RE = re.compile(r"[\u0600-\u06FFa-zA-Z][\u0600-\u06FFa-zA-Z0-9-]{3,}")
_FUZZY_TRANS = str.maketrans("أإآىةیک", "ااايهيك")
_EXACT_TRANS = str.maketrans("یک", "يك")


def _exact_key(text: str) -> str: return _DIACRITICS_RE.sub("", text).translate(_EXACT_TRANS).strip()
def _fuzzy_key(text: str) -> str: return _DIACRITICS_RE.sub("", text).translate(_FUZZY_TRANS).casefold().strip()
def _split_punct(token: str) -> tuple[str, str, str]:
    m = _PUNCT_SPLIT_RE.match(token)
    return (m.group(1), m.group(2), m.group(3)) if m else ("", token, "")

def _levenshtein_le_1(a: str, b: str) -> bool:
    """O(min(n, m)) exact check for Levenshtein edit distance <= 1."""
    if abs(len(a) - len(b)) > 1: return False
    if len(a) == len(b): return sum(ca != cb for ca, cb in zip(a, b)) <= 1
    short, long_s = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_s):
        if short[i] == long_s[j]: i += 1
        elif (diffs := diffs + 1) > 1: return False
        j += 1
    return True

def _precompute_base_lookup() -> tuple[dict[str, tuple[str, str]], dict[tuple[str, ...], tuple[str, str]], int]:
    single, phrases = {}, {}
    for src, dst in IRAQI_LEXICON_RULES.items():
        cat, parts = f"lexicon:{_RULE_CATEGORY.get(src, 'iraqi')}", tuple(_exact_key(p) for p in src.split() if p.strip())
        if len(parts) == 1:
            single[parts[0]] = (dst, cat)
        elif len(parts) > 1:
            phrases[parts] = (dst, cat)
    return single, phrases, max((len(k) for k in phrases), default=1)

_BASE_SINGLE, _BASE_PHRASES, _BASE_MAX_N = _precompute_base_lookup()


def extract_project_terms(project_dir: Path | str) -> list[str]:
    """Extract domain, brand, person, and product terms from PROJECT.md and STYLE.md."""
    base = Path(project_dir)
    if not base.is_dir():
        return []
    seen, terms = set(), []

    def _add(raw: str) -> None:
        cleaned = re.sub(r"[^\w\u0600-\u06FF\s-]", "", raw).strip(" -_")
        fk = _fuzzy_key(cleaned)
        if 4 <= len(cleaned) <= 48 and fk and fk not in _STOPWORDS and fk not in seen and not cleaned.isdigit():
            seen.add(fk); terms.append(cleaned)

    for fname in ("PROJECT.md", "STYLE.md"):
        fpath = base / fname
        if not fpath.is_file():
            continue
        try:
            content = re.sub(r"<!--.*?-->|https?://\S+", " ", fpath.read_text(encoding="utf-8", errors="ignore"), flags=re.S)
        except OSError:
            continue
        for pat in (r"\*\*([^*]{3,45})\*\*", r"`([^`]{3,45})`", r"[«\"']([^»\"']{3,45})[»\"']"):
            for m in re.findall(pat, content):
                _add(m)
                for sub in _WORD_EXTRACT_RE.findall(m): _add(sub)
        for s in (ln.strip() for ln in content.splitlines() if ln.strip()):
            if ":" in s or "：" in s:
                for chunk in re.split(r"[،,/|·—-]+", re.split(r"[:：]", s, maxsplit=1)[1]):
                    if 1 <= len(chunk.strip().split()) <= 3: _add(chunk.strip())
            for tok in _WORD_EXTRACT_RE.findall(s):
                if len(tok) >= 5: _add(tok)
    return terms[:120]


def _is_name_prefix(word: str) -> bool:
    k = _exact_key(word)
    return k in _PROPER_NAME_PREFIXES or (len(k) > 2 and k[0] in "وفبل" and k[1:] in _PROPER_NAME_PREFIXES)

def _join_prefix(pref: str, dst: str) -> str:
    if dst.startswith("ال"):
        if pref.endswith("ال"): return pref[:-2] + dst
        if pref == "لل": return "لل" + dst[2:]
    return pref + dst

def _snap_project_term(fk: str, core: str, proj_index: list[tuple[str, str]]) -> tuple[str, str | None]:
    for pfk, pterm in proj_index:
        if pfk == fk:
            return (pterm, "project_term_exact") if pterm != core else (core, None)
        if len(pfk) >= 5 and _levenshtein_le_1(fk, pfk):
            return pterm, "project_term_fuzzy"
    for pref in _PREFIXES:
        if fk.startswith(pref) and len(fk) - len(pref) >= 5:
            sfk = fk[len(pref):]
            for pfk, pterm in proj_index:
                if len(pfk) >= 5 and (sfk == pfk or _levenshtein_le_1(sfk, pfk)):
                    cand = _join_prefix(pref, pterm)
                    return (cand, "project_term_fuzzy") if cand != core else (core, None)
    return core, None


def _match_single_token(
    core: str, prev_core: str, single: dict[str, tuple[str, str]], proj_index: list[tuple[str, str]]
) -> tuple[str, str | None]:
    if not core:
        return core, None
    key = _exact_key(core)
    if key in _CHAN_FORMS and _is_name_prefix(prev_core):
        return core, None
    lex_hit = single.get(key)
    if lex_hit and (lex_hit[1] == "custom_lexicon" or lex_hit[1].startswith(("lexicon:iraqi_phonemes", "lexicon:iraqi_colloquial"))):
        return (lex_hit[0], lex_hit[1]) if lex_hit[0] != core else (core, None)
    fk = _fuzzy_key(core)
    if proj_index and len(fk) >= 5 and fk not in _STOPWORDS:
        snapped, reason = _snap_project_term(fk, core, proj_index)
        if reason or (snapped == core and any(pfk == fk for pfk, _ in proj_index)):
            return snapped, reason
    if lex_hit and lex_hit[0] != core:
        return lex_hit
    for pref in _PREFIXES:
        if key.startswith(pref) and len(key) - len(pref) >= 3:
            stem = key[len(pref):]
            if stem in _CHAN_FORMS:
                return (f"و{single[stem][0]}", single[stem][1]) if (pref == "و" and not _is_name_prefix(prev_core)) else (core, None)
            if stem in single and (pref in ("و", "ف") or not single[stem][1].startswith("lexicon:iraqi_phonemes")):
                cand = _join_prefix(pref, single[stem][0])
                return (cand, single[stem][1]) if cand != core else (core, None)
    return (core.translate(_EXACT_TRANS), "arabic_script_normalize") if _PERSIAN_LEAK_RE.search(core) else (core, None)


def _orthography_score(text: str, single: dict[str, tuple[str, str]]) -> float:
    ar_toks = [t for t in (_split_punct(x)[1] for x in _TOKEN_RE.findall(text)) if _ARABIC_CHAR_RE.search(t)]
    if not ar_toks:
        return 1.0
    remaining = iraqi_hits = 0
    prev = ""
    for t in ar_toks:
        ek = _exact_key(t)
        if _PERSIAN_LEAK_RE.search(t) or (ek in single and not (ek in _CHAN_FORMS and _is_name_prefix(prev))):
            remaining += 1
        if any(ch in t for ch in ("چ", "گ", "پ")) or ek in _CANONICAL_MARKERS:
            iraqi_hits += 1
        prev = t
    return round(max(0.0, min(1.0, 0.92 + 0.08 * min(1.0, iraqi_hits / max(1, min(len(ar_toks), 4))) - min(0.75, (remaining / len(ar_toks)) * 1.5))), 3)


def _apply_corrections(
    raws: list[str], single: dict[str, tuple[str, str]], phrases: dict[tuple[str, ...], tuple[str, str]], max_n: int,
    proj_index: list[tuple[str, str]], corrections: list[dict[str, Any]] | None, *,
    words: list[dict[str, Any]] | None = None, index_offset: int = 0, span_start: float | None = None, span_end: float | None = None,
) -> str:
    """Correct tokens/phrases while strictly preserving word list length and start/end timestamps."""
    n = len(raws)
    if not n:
        return ""
    keys = ["word" if "word" in w else "text" for w in words] if words else []
    out, i, prev_core = [], 0, ""
    while i < n:
        for span in range(min(max_n, n - i), 1, -1):
            sliced = [_split_punct(raws[i + k]) for k in range(span)]
            pkey = tuple(_exact_key(c) for _, c, _ in sliced)
            p_pref, hit = "", phrases.get(pkey)
            if hit is None and len(pkey[0]) > 2 and pkey[0][0] in "وفبل":
                hit = phrases.get((pkey[0][1:], *pkey[1:]))
                if hit is not None: p_pref = pkey[0][0]
            if hit is not None:
                dst, reason = f"{p_pref}{hit[0]}", hit[1]
                dst_parts, before, after = dst.split(), " ".join(raws[i:i + span]), f"{sliced[0][0]}{dst}{sliced[-1][2]}"
                if words is not None and len(dst_parts) == span:
                    for k in range(span):
                        words[i + k][keys[i + k]] = f"{sliced[k][0]}{dst_parts[k]}{sliced[k][2]}"
                out.append(after)
                if corrections is not None and before != after:
                    st, en = (words[i].get("start"), words[i + span - 1].get("end")) if words is not None else (span_start, span_end)
                    corrections.append({"index": index_offset + i, "start": st, "end": en, "before": before, "after": after, "reason": f"phrase:{reason}"})
                prev_core, i = dst_parts[-1], i + span
                break
        else:
            lead, core, trail = _split_punct(raws[i])
            fixed, reason = _match_single_token(core, prev_core, single, proj_index)
            after = f"{lead}{fixed}{trail}"
            if words is not None:
                words[i][keys[i]] = after
            out.append(after)
            if corrections is not None and reason and after != raws[i]:
                st, en = (words[i].get("start"), words[i].get("end")) if words is not None else (span_start, span_end)
                corrections.append({"index": index_offset + i, "start": st, "end": en, "before": raws[i], "after": after, "reason": reason})
            prev_core, i = fixed, i + 1
    return " ".join(out)


def correct_iraqi_transcript(
    transcript: dict[str, Any] | str, *, project_terms: list[str] | None = None, custom_lexicon: dict[str, str] | None = None
) -> dict[str, Any]:
    """Post-correct Whisper-style Iraqi Arabic transcripts while strictly preserving timestamps."""
    data = {"text": transcript, "segments": [], "words": []} if isinstance(transcript, str) else copy.deepcopy(transcript or {})
    single = dict(_BASE_SINGLE) if custom_lexicon else _BASE_SINGLE
    phrases = dict(_BASE_PHRASES) if (custom_lexicon or project_terms) else _BASE_PHRASES
    max_n = _BASE_MAX_N
    for src, dst in (custom_lexicon or {}).items():
        parts = tuple(_exact_key(p) for p in str(src).split() if p.strip())
        if len(parts) == 1:
            single[parts[0]] = (str(dst), "custom_lexicon")
        elif len(parts) > 1:
            phrases[parts], max_n = (str(dst), "custom_lexicon"), max(max_n, len(parts))
    proj_index = [(_fuzzy_key(t), t.strip()) for t in (project_terms or []) if len(_fuzzy_key(t)) >= 5]
    for t in (project_terms or []):
        parts = tuple(_exact_key(p) for p in t.split() if p.strip())
        if len(parts) > 1 and parts not in phrases:
            phrases[parts], max_n = (t.strip(), "project_term_phrase"), max(max_n, len(parts))
    wraws = lambda ws: [str(w.get("word" if "word" in w else "text", "")) for w in ws]
    corrections: list[dict[str, Any]] = []
    segments, top_words = data.get("segments") or [], data.get("words") or []
    rebuilt_top = _apply_corrections(wraws(top_words), single, phrases, max_n, proj_index, corrections, words=top_words) if top_words else ""
    if segments:
        seg_texts, collected, offset = [], [], 0
        for seg in (s for s in segments if isinstance(s, dict)):
            swords, rec = seg.get("words") or [], (None if top_words else corrections)
            seg["text"] = (
                _apply_corrections(wraws(swords), single, phrases, max_n, proj_index, rec, words=swords, index_offset=offset)
                if swords else _apply_corrections(_TOKEN_RE.findall(str(seg.get("text", ""))), single, phrases, max_n, proj_index, rec, span_start=seg.get("start"), span_end=seg.get("end"))
            )
            if swords:
                offset += len(swords)
                collected.extend(swords)
            if seg["text"]:
                seg_texts.append(seg["text"])
        if not top_words and collected:
            top_words = copy.deepcopy(collected)
        final_text = " ".join(seg_texts) if seg_texts else rebuilt_top
    else:
        final_text = rebuilt_top if top_words else _apply_corrections(_TOKEN_RE.findall(str(data.get("text", ""))), single, phrases, max_n, proj_index, corrections)
    return {**data, "text": final_text, "segments": segments, "words": top_words, "corrections": corrections, "correction_count": len(corrections), "iraqi_orthography_score": _orthography_score(final_text, single)}


# --- Part 2: Prosody, Dramatic Pause & Breath Voiceover Director ---

_ROLE_PRESETS: dict[str, dict[str, Any]] = {
    "hook_interrupt": {"speed": 1.04, "stability": 0.42, "similarity_boost": 0.80, "style": 0.58, "pause_after_ms": 270, "dynamic_gain_db": 1.2, "breath_hint": "crisp_inhalation_before_attack", "ar_note": "بداية خاطفة بنبرة واثقة تشد الانتباه بأول ثانية"},
    "pain_setup": {"speed": 0.98, "stability": 0.56, "similarity_boost": 0.78, "style": 0.36, "pause_after_ms": 220, "dynamic_gain_db": -0.3, "breath_hint": "soft_empathic_exhale", "ar_note": "نبرة قريبة ومتعاطفة تشرح المشكلة بدون مبالغة"},
    "contrast_pivot": {"speed": 0.95, "stability": 0.48, "similarity_boost": 0.82, "style": 0.52, "pause_after_ms": 290, "dynamic_gain_db": 0.6, "breath_hint": "deliberate_beat_inhale", "ar_note": "وقفة خفيفة قبل التحول تبرز المفارقة وتحضّر للسر"},
    "authority_proof": {"speed": 0.97, "stability": 0.68, "similarity_boost": 0.85, "style": 0.28, "pause_after_ms": 240, "dynamic_gain_db": 0.2, "breath_hint": "grounded_chest_breath", "ar_note": "صوت ثابت ومتمكّن يرسّخ المصداقية والأرقام بهدوء"},
    "climax_emphasis": {"speed": 0.93, "stability": 0.38, "similarity_boost": 0.82, "style": 0.66, "pause_after_ms": 320, "dynamic_gain_db": 1.5, "breath_hint": "dramatic_hold_and_release", "ar_note": "ذروة الإقناع: إبطاء مقصود مع سكتة تنفّس وراها"},
    "warm_cta": {"speed": 1.00, "stability": 0.62, "similarity_boost": 0.84, "style": 0.44, "pause_after_ms": 200, "dynamic_gain_db": 0.4, "breath_hint": "warm_smiling_close", "ar_note": "ختام دافي ومباشر يدعو للخطوة الجاية بسلاسة"},
}
_PERSONA_PROFILES: dict[str, dict[str, Any]] = {
    "confident_modern_iraqi": {"speed_mul": 1.00, "stab_d": 0.00, "style_d": 0.00, "label": "عراقي عصري واثق"},
    "warm_baghdadi_storyteller": {"speed_mul": 0.95, "stab_d": 0.06, "style_d": 0.06, "label": "حكواتي بغدادي دافي"},
    "energetic_commerce_closer": {"speed_mul": 1.05, "stab_d": -0.04, "style_d": 0.10, "label": "إعلاني تجاري حماسي"},
    "calm_documentary_authority": {"speed_mul": 0.92, "stab_d": 0.10, "style_d": -0.08, "label": "وثائقي رصين وهادي"},
}
_PACE_PROFILES: dict[str, tuple[float, float]] = {"fast": (1.07, 0.85), "balanced": (1.00, 1.00), "slow": (0.92, 1.12), "deliberate": (0.92, 1.12)}
_PIVOT_SPLIT_RE = re.compile(r"(?<=\S)(?<!مو)(?<!كلش)\s+(?=(?:إذا\s+تريد|اذا\s+تريد|(?:و)?بس\b|زين\b|(?:و)?السر\b|يعني\b|(?:و)?تخيّل\b|(?:و)?تخيل\b|(?:و)?اكتب\b|راسلنا\b|تواصل\b|اطلب\b))")
_CTA_CUES = ("اكتب", "راسلنا", "تواصل", "اطلب", "اضغط", "احجز", "سجل", "بالتعليقات", "بالخاص", "واتساب", "الرابط", "إذا تريد", "اذا تريد", "نراسلك", "الدفع عند الاستلام", "كاش عند الاستلام")
_PIVOT_CUES = ("بس", "وبس", "لكن", "زين", "يعني", "السر", "والسر", "الحقيقة", "المفاجأة", "مو بس")
_PROOF_CUES = ("جربنا", "النتيجة", "نتيجة", "دليل", "ضمان", "مضمون", "أصلي", "مشروع", "عميل", "زبون", "بغداد", "البصرة", "أربيل", "خبرة", "ستوديو", "بيج", "بيجات", "ستورات")
_PAIN_CUES = ("مشكلة", "تمل", "ملل", "يضيع", "خسارة", "تخسر", "غالي", "صعب", "تعب", "غلط", "أغلب", "معظم", "تعاني", "ماكو", "متجيب", "ميجيب", "يفشل", "بدون")
_CLIMAX_CUES = ("تخيّل", "تخيل", "رهيب", "رهيبة", "خيالي", "فرق", "الفرق", "مستحيل", "أقوى", "اقوى", "أفضل", "افضل", "ثواني", "فوراً", "حقيقي", "يشد")


_EMPHASIS_PRIORITY = frozenset(_fuzzy_key(w) for w in (*_CTA_CUES, *_CLIMAX_CUES, *_PROOF_CUES, "السر", "ليش", "شلون", "شگد"))
_PIVOT_FIRST = frozenset(_fuzzy_key(c) for c in _PIVOT_CUES)


def _split_rhetorical_clauses(script_ar: str) -> list[str]:
    clauses: list[str] = []
    for seg in (p.strip() for p in re.split(r"(?<=[.!?؟؛\n])\s+|\n+", re.sub(r"[ \t]+", " ", (script_ar or "").strip())) if p.strip()):
        merged: list[str] = []
        for cp in (c.strip() for c in re.split(r"(?<=[،,])\s+", seg) if c.strip()):
            if merged and (len(cp.split()) < 3 or len(merged[-1].split()) < 3): merged[-1] += f" {cp}"
            else: merged.append(cp)
        for chunk in merged:
            parts = [s.strip() for s in _PIVOT_SPLIT_RE.split(chunk) if s.strip()]
            buf: list[str] = []
            for item in parts:
                if buf and len(buf[-1].split()) == 1: buf[-1] += f" {item}"
                elif buf and len(item.split()) == 1: buf[-1] += f" {item}"
                else: buf.append(item)
            clauses.extend(buf)
    return clauses


def _classify_clause(text: str, idx: int, total: int) -> str:
    fk = _fuzzy_key(text)
    first = fk.split()[0] if fk else ""
    has_cta = any(_fuzzy_key(c) in fk for c in _CTA_CUES)
    has_pivot = first in _PIVOT_FIRST or any(f" {_fuzzy_key(c)} " in f" {fk} " for c in ("بس", "السر", "زين", "يعني"))
    has_proof = bool(re.search(r"\d+|%", text)) or any(_fuzzy_key(c) in fk for c in _PROOF_CUES)
    has_pain = any(_fuzzy_key(c) in fk for c in _PAIN_CUES)
    has_climax = any(_fuzzy_key(c) in fk for c in _CLIMAX_CUES)
    if idx == 0: return "warm_cta" if (total == 1 and has_cta and "?" not in text and "؟" not in text) else "hook_interrupt"
    if has_cta and (idx >= total - 2 or first in {"اكتب", "راسلنا", "تواصل", "اطلب", "اذا"}): return "warm_cta"
    if first in {"تخيل", "وتخيل"} or (has_climax and idx >= max(1, total // 2) and not has_proof): return "climax_emphasis"
    if first in {"بس", "وبس", "لكن", "زين", "يعني", "السر", "والسر"} or (has_pivot and not has_proof and idx < total - 1): return "contrast_pivot"
    if has_proof: return "authority_proof"
    if has_pain and idx <= max(1, total // 2): return "pain_setup"
    if has_climax or ("!" in text and idx >= total // 2): return "climax_emphasis"
    pos = idx / max(1, total - 1)
    return "pain_setup" if pos < 0.35 else "contrast_pivot" if pos < 0.55 else "authority_proof" if pos < 0.78 else ("warm_cta" if idx == total - 1 and has_cta else "climax_emphasis")


def _extract_emphasis_words(text: str) -> list[str]:
    scored = [
        ((4 if re.search(r"\d|%", c) else 0) + (3 if fk in _EMPHASIS_PRIORITY else 0) + (2 if any(x in c for x in ("چ", "گ", "پ")) else 0) + (1 if len(fk) >= 6 else 0), -i, c)
        for i, raw in enumerate(_TOKEN_RE.findall(text)) if len(fk := _fuzzy_key(c := _split_punct(raw)[1])) >= 2 and fk not in _STOPWORDS
    ]
    return list(dict.fromkeys(w for _, _, w in sorted(scored, reverse=True)))[:3]


def direct_iraqi_prosody(script_ar: str, *, persona: str = "confident_modern_iraqi", pace: str = "balanced") -> dict[str, Any]:
    """Split an Iraqi Arabic script into expressive vocal beats with TTS & breath controls."""
    prof = _PERSONA_PROFILES.get(persona, _PERSONA_PROFILES["confident_modern_iraqi"])
    speed_pace, pause_pace = _PACE_PROFILES.get(pace, _PACE_PROFILES["balanced"])
    raw_clauses = _split_rhetorical_clauses(script_ar)
    clauses: list[dict[str, Any]] = []
    el_lines = [f"Persona: {persona} ({prof['label']}) | Pace: {pace} | Model: eleven_v4 / eleven_v3"]
    vox_lines = [f"توجيه الأداء (VoxCPM2 — {prof['label']} | إيقاع: {pace}):"]
    for idx, text in enumerate(raw_clauses):
        role = _classify_clause(text, idx, len(raw_clauses))
        p = _ROLE_PRESETS[role]
        speed = round(max(0.75, min(1.20, p["speed"] * prof["speed_mul"] * speed_pace)), 3)
        stability = round(max(0.25, min(0.90, p["stability"] + prof["stab_d"])), 3)
        similarity, style = round(max(0.60, min(0.95, p["similarity_boost"])), 3), round(max(0.10, min(0.85, p["style"] + prof["style_d"])), 3)
        pause_ms = max(180, min(340, int(round(p["pause_after_ms"] * pause_pace))))
        emph = _extract_emphasis_words(text)
        dur = round(max(0.6, (max(1, len(text.split())) / (2.45 * speed)) + (pause_ms / 1000.0)), 2)
        clauses.append({"index": idx, "text": text, "role": role, "speed": speed, "stability": stability, "similarity_boost": similarity, "style": style, "pause_after_ms": pause_ms, "breath_hint": p["breath_hint"], "dynamic_gain_db": float(p["dynamic_gain_db"]), "emphasis_words": emph, "estimated_dur_sec": dur})
        el_lines.append(f"[{idx + 1}:{role}] (speed={speed}, stab={stability}, sim={similarity}, style={style}, breath={p['breath_hint']}) {text} <break time=\"{pause_ms}ms\"/>")
        vox_lines.append(f"{idx + 1}. [{role}] {p['ar_note']} | شدّد على: ({'، '.join(emph) or '—'}) | وقفة تنفّس: {pause_ms}ms — «{text}»")
    return {"version": VERSION, "persona": persona, "pace": pace, "clauses": clauses, "clause_count": len(clauses), "total_estimated_dur_sec": round(sum(c["estimated_dur_sec"] for c in clauses), 2), "elevenlabs_prompt_plan": "\n".join(el_lines), "voxcpm_delivery_notes": "\n".join(vox_lines)}


def build_prosody_ffmpeg_filter(clauses: list[dict[str, Any]]) -> str:
    """Build an FFmpeg filter_complex with per-clause volume contour, pauses, and 15ms crossfades."""
    if not clauses:
        return ""
    chains = [
        f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={max(-3.0, min(3.0, float(c.get('dynamic_gain_db', 0.0)))):+.2f}dB,apad=pad_dur={(max(180, min(380, int(c.get('pause_after_ms', 220)))) / 1000.0) + (0.015 if i < len(clauses) - 1 else 0.0):.3f}[c{i}]"
        for i, c in enumerate(clauses)
    ]
    if len(clauses) == 1:
        return ";".join(chains + ["[c0]afade=t=in:d=0.015,alimiter=limit=0.95:level=false[aout]"])
    prev = "c0"
    for i in range(1, len(clauses)):
        chains.append(f"[{prev}][c{i}]acrossfade=d=0.015:c1=tri:c2=tri[m{i}]")
        prev = f"m{i}"
    return ";".join(chains + [f"[{prev}]alimiter=limit=0.95:level=false[aout]"])
