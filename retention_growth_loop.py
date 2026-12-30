"""Iraqi A/B/C Hook Variant Generator & Empirical Retention/Meta Ads Feedback Loop.

Pure Python 3.13 stdlib module for Sadeq Studio v0.29.0:
- A/B/C Iraqi first-3s hook variants + 9:16/4:5/1:1 safe-zone layouts & timeline patches.
- Empirical [Observed] Meta Ads & Reels outcome logging, composite scoring & LEARNINGS.md sync.
- Exact timeline/layer retention drop-off diagnosis in Iraqi Arabic.
- Bayesian-smoothed Style Pack & Hook Variant empirical leaderboard.
"""
from __future__ import annotations

import copy, hashlib, json, math, os, re, tempfile, uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCHEMA_VERSION = "sadeq.campaign_outcomes.v1"
BAGHDAD_TZ = ZoneInfo("Asia/Baghdad")
HOOK_WINDOW_END_SEC = 2.80
STATIC_HOLD_LIMIT_SEC = 2.80
VALID_PLATFORMS = ("instagram_reels", "meta_ads_fb_ig", "tiktok")
DEFAULT_PLACEMENTS = ("9:16", "4:5", "1:1")
PILLAR_WEIGHTS = {"hook_retention": 0.30, "watch_completion": 0.25, "engagement_ctr": 0.20, "cod_roas_efficiency": 0.25}
_GENERATED_END_MARKER = "<!-- /sadeq:generated -->"
_OBSERVED_HEADER = "## سجل نتائج الحملات [Observed]"
_TEXT_LAYER_TYPES = {"text", "depthTitle", "calloutFrame", "lowerThird", "paperQuote", "stackTag"}
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")

# Metric schema: (key, min_val, max_val, is_int)
_METRIC_FIELDS: tuple[tuple[str, float, float | None, bool], ...] = (
    ("views", 0.0, None, True), ("hold_3s_pct", 0.0, 100.0, False), ("watch_50_pct", 0.0, 100.0, False),
    ("avg_watch_sec", 0.0, None, False), ("video_duration_sec", 0.01, None, False), ("dropoff_sec", 0.0, None, False),
    ("ctr_pct", 0.0, 100.0, False), ("cpc_usd", 0.0, None, False), ("cpa_usd", 0.0, None, False),
    ("roas", 0.0, None, False), ("cod_orders_iraq", 0.0, None, True), ("comment_keyword_count", 0.0, None, True),
)

# Multi-placement safe-zone presets per IG/FB/TikTok UI chrome (% & base px at 1080px width).
PLACEMENT_SPECS: dict[str, dict[str, Any]] = {
    "9:16": {"label": "Reels / TikTok Vertical", "width": 1080, "height": 1920,
             "safe_zone": {"top_pct": 14.0, "bottom_pct": 76.0, "left_pct": 6.0, "right_pct": 84.0},
             "caption_base": {"x": 45.0, "y": 63.0, "max_width_pct": 74.0, "font_size": 56, "line_height": 1.42},
             "title_base": {"x": 45.0, "y": 26.0, "max_width_pct": 76.0, "font_size": 84, "line_height": 1.28}},
    "4:5":  {"label": "Meta Feed (IG / FB)", "width": 1080, "height": 1350,
             "safe_zone": {"top_pct": 8.0, "bottom_pct": 86.0, "left_pct": 6.0, "right_pct": 94.0},
             "caption_base": {"x": 50.0, "y": 74.0, "max_width_pct": 84.0, "font_size": 50, "line_height": 1.42},
             "title_base": {"x": 50.0, "y": 20.0, "max_width_pct": 84.0, "font_size": 74, "line_height": 1.28}},
    "1:1":  {"label": "Square Feed / Carousel", "width": 1080, "height": 1080,
             "safe_zone": {"top_pct": 7.0, "bottom_pct": 88.0, "left_pct": 6.0, "right_pct": 94.0},
             "caption_base": {"x": 50.0, "y": 78.0, "max_width_pct": 84.0, "font_size": 44, "line_height": 1.42},
             "title_base": {"x": 50.0, "y": 18.0, "max_width_pct": 84.0, "font_size": 66, "line_height": 1.28}},
}


def _now_iso() -> str: return datetime.now(BAGHDAD_TZ).isoformat(timespec="seconds")
def _clamp(val: float, low: float, high: float) -> float: return max(low, min(high, val))
def _lin(val: float, low: float, span: float) -> float: return _clamp((val - low) / span * 100.0, 0.0, 100.0)
def _store_path(data_dir: Path | str) -> Path: return Path(data_dir).expanduser().resolve() / "studio-memory" / "campaign_outcomes.json"


def _finite_num(value: Any, name: str, *, low: float = 0.0, high: float | None = None, integer: bool = False) -> float | int | None:
    if value is None or value == "": return None
    if isinstance(value, bool): raise ValueError(f"{name} must be numeric, not bool")
    try: num = float(value)
    except (TypeError, ValueError) as exc: raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(num) or num < low or (high is not None and num > high):
        raise ValueError(f"{name} out of range [{low}, {high if high is not None else 'inf'}]")
    if integer:
        if num != int(num): raise ValueError(f"{name} must be an integer")
        return int(num)
    return round(num, 4)


def _normalize_hook_variant(raw: Any) -> str:
    val = str(raw or "none").strip().lower()
    if not val or val in ("none", "control", "custom"): return val or "none"
    for code in ("a", "b", "c"):
        if val in (code, f"work_{code}") or val.startswith(f"{code}_"): return code.upper()
    raise ValueError(f"Unsupported hook_variant {raw!r}; expected A, B, C, control, or none")


def _fit_arabic_font(text: str, base_size: int, max_width_px: int, *, min_size: int = 28) -> int:
    clean = re.sub(r"\s+", " ", text.strip())
    if not clean: return base_size
    est_px = max(12.0, len(clean) / 2.0) * base_size * 0.45
    return base_size if est_px <= max_width_px else max(min_size, min(base_size, int(base_size * max_width_px / est_px)))


def _build_placement_layout(placement: str, title_text: str, caption_text: str) -> dict[str, Any]:
    spec = PLACEMENT_SPECS[placement]
    w, h, sz, cap, tit = spec["width"], spec["height"], spec["safe_zone"], spec["caption_base"], spec["title_base"]
    cap_px, tit_px = round(w * cap["max_width_pct"] / 100.0), round(w * tit["max_width_pct"] / 100.0)
    in_safe = lambda b: (b["x"] - b["max_width_pct"] / 2 >= sz["left_pct"] and b["x"] + b["max_width_pct"] / 2 <= sz["right_pct"]
                         and sz["top_pct"] <= b["y"] <= sz["bottom_pct"])
    return {
        "aspect_ratio": placement, "label": spec["label"], "width": w, "height": h,
        "safe_zone": {**sz, "top_px": round(h * sz["top_pct"] / 100), "bottom_px": round(h * sz["bottom_pct"] / 100),
                      "left_px": round(w * sz["left_pct"] / 100), "right_px": round(w * sz["right_pct"] / 100)},
        "caption": {"x": cap["x"], "y": cap["y"], "fontSize": _fit_arabic_font(caption_text, cap["font_size"], cap_px, min_size=26),
                    "maxWidth": cap_px, "maxWidthPct": cap["max_width_pct"], "lineHeight": cap["line_height"], "dir": "rtl"},
        "hook_title": {"x": tit["x"], "y": tit["y"], "fontSize": _fit_arabic_font(title_text, tit["font_size"], tit_px, min_size=34),
                       "maxWidth": tit_px, "maxWidthPct": tit["max_width_pct"], "lineHeight": tit["line_height"], "dir": "rtl"},
        "clips_ui_chrome": not (in_safe(cap) and in_safe(tit)),
    }


def _merge_hook_layers(base_layers: list[dict[str, Any]] | None, hook_layers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    if not base_layers: return copy.deepcopy(hook_layers), []
    kept, replaced = [], []
    for raw in base_layers:
        ly = copy.deepcopy(raw)
        start, end = float(ly.get("start", 0.0)), float(ly.get("end", 0.0))
        if (ly.get("type") in _TEXT_LAYER_TYPES or ly.get("track") in ("caption", "title")) and start < HOOK_WINDOW_END_SEC:
            if end <= HOOK_WINDOW_END_SEC + 0.25:
                if ly.get("id"): replaced.append(str(ly["id"]))
                continue
            ly["start"] = HOOK_WINDOW_END_SEC
        kept.append(ly)
    return copy.deepcopy(hook_layers) + kept, replaced

def _make_text_layer(seed: str, name: str, track: str, text: str, start: float, box: dict[str, Any], color: str, motion: str, exit_motion: str) -> dict[str, Any]:
    return {"id": hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12], "type": "text", "name": name, "track": track,
            "text": text, "start": start, "end": HOOK_WINDOW_END_SEC, "x": box["x"], "y": box["y"],
            "width": box["maxWidthPct"], "fontSize": box["fontSize"], "font": "Alexandria", "color": color,
            "opacity": 1.0, "rotation": 0.0, "motion": motion, "enterDuration": 0.32, "exitDuration": 0.24,
            "exitMotion": exit_motion, "enabled": True}


def generate_abc_hook_variants(
    topic_ar: str, *, style_pack: str = "custom-infinite-spatial-3d-canvas", offer_or_cta: str = "اكتب AI بالتعليقات",
    core_benefit: str = "", placements: list[str] | None = None, base_layers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate 3 Iraqi Arabic 0.00-2.80s hook variants, multi-placement safe zones & timeline patches."""
    topic = re.sub(r"\s+", " ", str(topic_ar or "")).strip()
    if not topic: raise ValueError("topic_ar must be a non-empty Arabic string")
    cta = re.sub(r"\s+", " ", str(offer_or_cta or "اكتب AI بالتعليقات")).strip()
    benefit = re.sub(r"\s+", " ", str(core_benefit or "")).strip() or f"نتيجة واضحة ومباشرة في {topic}"
    chosen = list(dict.fromkeys(placements or DEFAULT_PLACEMENTS))
    bad = [p for p in chosen if p not in PLACEMENT_SPECS]
    if bad: raise ValueError(f"Unsupported placements {bad}; expected subset of {list(PLACEMENT_SPECS)}")

    blueprints = (
        ("A_contrarian_shock", "A", "Work A", "كسر التوقع (صدمة فكرية)",
         f"كلشي سمعته عن {topic} طلع غلط!", f"لا تضيع وقتك بالطريقة القديمة — شوف شلون تحصل {benefit}.",
         f"لحظة… كلشي سمعته عن {topic} طلع غلط، والسبب أبسط مما تتخيل.",
         "kinetic", "pop", "whip_off", "#FFD166", {"mode": "punchIn", "scale": 1.14, "easing": "aeSnappy", "at": 0.0, "hold": 2.8}),
        ("B_result_proof_first", "B", "Work B", "النتيجة والدليل أولاً",
         "شوف النتيجة بعينك قبل ما نبدي!", f"هذا الدليل الفعلي ويا {topic}: {benefit}.",
         f"شوف هالنتيجة بعينك قبل ما أشرحلك خطوة وحدة عن {topic}.",
         "pop", "fade", "mask_retract", "#7CE8FF", {"mode": "pushIn", "scale": 1.09, "easing": "aeSilk", "at": 0.0, "hold": 2.8}),
        ("C_iraqi_pain_question", "C", "Work C", "سؤال ألم عراقي مباشر",
         f"ليش {topic} ياخذ منك وقت وجهد بلا نتيجة؟", f"كمّل ٣ ثواني وشوف شلون توصل لـ {benefit} بدون تعقيد.",
         f"هم مجرّب تتعب على {topic} وبالأخير ما تشوف نتيجة؟ شوف الحل هسة.",
         "blur", "blur", "recede_blur", "#FF9F7A", {"mode": "handheld", "scale": 1.06, "easing": "aeEasy", "at": 0.0, "hold": 2.8}),
    )

    variants, placement_summary, primary = {}, {}, chosen[0]
    for vkey, vcode, wlabel, angle, title_ar, sub_ar, opener_ar, motion, exit_m, life_exit, color, cam in blueprints:
        by_pl = {}
        for pl in chosen:
            layout = _build_placement_layout(pl, title_ar, sub_ar)
            placement_summary.setdefault(pl, layout)
            hook_layers = [
                _make_text_layer(f"{vkey}:{pl}:title:{topic}", f"{wlabel} Hook Title ({pl})", "title",
                                 title_ar, 0.0, layout["hook_title"], "#FFFFFF", motion, exit_m),
                _make_text_layer(f"{vkey}:{pl}:caption:{topic}", f"{wlabel} Hook Cue ({pl})", "caption",
                                 sub_ar, 0.18, layout["caption"], color, motion, exit_m),
            ]
            merged, replaced = _merge_hook_layers(base_layers, hook_layers)
            by_pl[pl] = {
                "placement": pl, "layout": layout, "hook_layers": hook_layers, "merged_layers": merged,
                "replaced_layer_ids": replaced, "camera_override": copy.deepcopy(cam),
                "work_spawn_spec": {"work_label": wlabel, "hook_variant": vcode, "style_pack": style_pack,
                                    "ratio": pl, "window_sec": [0.0, HOOK_WINDOW_END_SEC], "exit_lifecycle_mode": life_exit},
            }
        p0 = by_pl[primary]
        variants[vkey] = {
            "variant_key": vkey, "variant_code": vcode, "work_label": wlabel, "angle_ar": angle,
            "window_sec": [0.0, HOOK_WINDOW_END_SEC], "hook_title_ar": title_ar, "hook_subline_ar": sub_ar,
            "spoken_opener_ar": opener_ar, "cta_ar": cta, "style_pack": style_pack, "data_tag": "[Modeled]",
            "timeline_patches": {"primary_placement": primary, "hook_layers": p0["hook_layers"],
                                 "merged_layers": p0["merged_layers"], "replaced_layer_ids": p0["replaced_layer_ids"],
                                 "camera_override": p0["camera_override"], "by_placement": by_pl},
        }
    return {
        "data_tag": "[Modeled]",
        "evidence_note": "Creative A/B/C hook hypotheses — publish and log [Observed] metrics to validate winners.",
        "topic_ar": topic, "core_benefit_ar": benefit, "offer_or_cta_ar": cta, "style_pack": style_pack,
        "hook_window_sec": [0.0, HOOK_WINDOW_END_SEC], "placements": placement_summary, "variants": variants,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True); raise

def _load_outcomes(path: Path) -> dict[str, Any]:
    if not path.is_file(): return {"schema_version": SCHEMA_VERSION, "updated_at": None, "records": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("records"), list): raise ValueError(f"Corrupted outcomes store: {path}")
    return raw

def _rate_or_log(count: float, views: int | None, per_1k_cap: float, log_cap: float) -> float:
    return _lin(count / views * 1000.0, 0.0, per_1k_cap) if (views and views > 0) else _lin(math.log1p(count), 0.0, math.log1p(log_cap))

def _compute_composite_score(m: dict[str, Any]) -> dict[str, Any]:
    pillars: dict[str, dict[str, Any]] = {}
    if m["hold_3s_pct"] is not None:
        pillars["hook_retention"] = {"score": round(_lin(m["hold_3s_pct"], 10.0, 45.0), 2), "signals": ["hold_3s_pct"]}
    w_sigs = [(k, s) for k, s in (
        ("watch_50_pct", _lin(m["watch_50_pct"], 5.0, 40.0) if m["watch_50_pct"] is not None else None),
        ("avg_watch_ratio", _lin(m["avg_watch_sec"] / m["video_duration_sec"], 0.0, 0.85) if (m["avg_watch_sec"] is not None and m["video_duration_sec"]) else None),
    ) if s is not None]
    if w_sigs: pillars["watch_completion"] = {"score": round(sum(s for _, s in w_sigs) / len(w_sigs), 2), "signals": [k for k, _ in w_sigs]}
    e_sigs = [(k, s) for k, s in (
        ("ctr_pct", _lin(m["ctr_pct"], 0.0, 3.5) if m["ctr_pct"] is not None else None),
        ("comment_keyword_count", _rate_or_log(m["comment_keyword_count"], m["views"], 15.0, 100.0) if m["comment_keyword_count"] is not None else None),
    ) if s is not None]
    if e_sigs: pillars["engagement_ctr"] = {"score": round(sum(s for _, s in e_sigs) / len(e_sigs), 2), "signals": [k for k, _ in e_sigs]}
    paid_w = {"roas": 0.40, "cpa_usd": 0.30, "cod_orders_iraq": 0.20, "cpc_usd": 0.10}
    p_scores = {k: v for k, v in (
        ("roas", _lin(m["roas"], 0.0, 4.0) if m["roas"] is not None else None),
        ("cpa_usd", _clamp((16.0 - m["cpa_usd"]) / 14.0 * 100.0, 0.0, 100.0) if m["cpa_usd"] is not None else None),
        ("cpc_usd", _clamp((0.65 - m["cpc_usd"]) / 0.60 * 100.0, 0.0, 100.0) if m["cpc_usd"] is not None else None),
        ("cod_orders_iraq", _rate_or_log(m["cod_orders_iraq"], m["views"], 6.0, 30.0) if m["cod_orders_iraq"] is not None else None),
    ) if v is not None}
    if p_scores:
        ws = sum(paid_w[k] for k in p_scores)
        pillars["cod_roas_efficiency"] = {"score": round(sum(p_scores[k] * paid_w[k] / ws for k in p_scores), 2), "signals": list(p_scores)}
    active_w = sum(PILLAR_WEIGHTS[k] for k in pillars)
    if active_w == 0.0:
        return {"composite_score": None, "signal_coverage_pct": 0.0, "mode": "insufficient_metrics", "grade_ar": "بيانات غير كافية", "pillars": {}}
    detailed, total = {}, 0.0
    for k, info in pillars.items():
        nw = PILLAR_WEIGHTS[k] / active_w
        total += info["score"] * nw
        detailed[k] = {"score": info["score"], "base_weight": PILLAR_WEIGHTS[k], "normalized_weight": round(nw, 4), "signals_used": info["signals"]}
    score = round(_clamp(total, 0.0, 100.0), 2)
    has_org = any(k in pillars for k in ("hook_retention", "watch_completion")) or ("engagement_ctr" in pillars and "comment_keyword_count" in pillars["engagement_ctr"]["signals"])
    has_paid = "cod_roas_efficiency" in pillars or ("engagement_ctr" in pillars and "ctr_pct" in pillars["engagement_ctr"]["signals"])
    mode = "hybrid_organic_paid" if (has_org and has_paid) else ("paid_ads_only" if has_paid else "organic_retention_only")
    grade_ar = "ممتاز" if score >= 80 else ("قوي" if score >= 65 else ("متوسط" if score >= 45 else "يحتاج تعديل"))
    return {"composite_score": score, "signal_coverage_pct": round(active_w * 100.0, 1), "mode": mode, "grade_ar": grade_ar, "pillars": detailed}


def _sync_project_learnings(data_dir: Path, record: dict[str, Any]) -> str | None:
    proj_id = record["project_id"]
    if not _SAFE_ID_RE.fullmatch(proj_id) or proj_id in (".", ".."): return None
    target_dir = next((d for d in (data_dir / proj_id, data_dir / "projects" / proj_id) if d.is_dir()), None)
    if target_dir is None: return None
    learnings, m = target_dir / "LEARNINGS.md", record["metrics"]
    parts = [f"work={record['work_id']}", f"style={record['style_pack']}", f"hook={record['hook_variant']}",
             f"platform={record['platform']}", f"score={record['composite_score']}/100" if record["composite_score"] is not None else "score=N/A"]
    parts.extend(f"{lbl}={m[k]}{sfx}" for lbl, k, sfx in (("hold3s", "hold_3s_pct", "%"), ("watch50", "watch_50_pct", "%"),
                 ("ctr", "ctr_pct", "%"), ("roas", "roas", "x"), ("cod", "cod_orders_iraq", ""), ("dropoff", "dropoff_sec", "s")) if m.get(k) is not None)
    line = f"- [{record['recorded_at']}] [Observed] " + " | ".join(parts)
    if learnings.is_file():
        text = learnings.read_text(encoding="utf-8")
        if _GENERATED_END_MARKER in text:
            blk = f"\n{line}\n" if _OBSERVED_HEADER in text else f"\n{_OBSERVED_HEADER}\n\n{line}\n"
            updated = text.replace(_GENERATED_END_MARKER, blk + _GENERATED_END_MARKER, 1)
        else:
            updated = f"{text}{'' if text.endswith('\n') else '\n'}{'' if _OBSERVED_HEADER in text else f'\n{_OBSERVED_HEADER}\n\n'}{line}\n"
    else:
        updated = f"# LEARNINGS — {proj_id}\n\n{_OBSERVED_HEADER}\n\n{line}\n"
    _atomic_write_text(learnings, updated)
    return str(learnings)


def record_campaign_outcome(data_dir: Path | str, payload: dict[str, Any], *, sync_learnings: bool = True) -> dict[str, Any]:
    """Record a real [Observed] Meta Ads / Reels campaign outcome with atomic JSON persistence."""
    if not isinstance(payload, dict): raise ValueError("payload must be a dict")
    project_id, work_id = str(payload.get("project_id") or "").strip(), str(payload.get("work_id") or "").strip()
    if not project_id or not work_id: raise ValueError("project_id and work_id are required")
    platform = str(payload.get("platform") or "").strip()
    if platform not in VALID_PLATFORMS: raise ValueError(f"Unsupported platform {platform!r}; expected one of {VALID_PLATFORMS}")
    metrics = {k: _finite_num(payload.get(k), k, low=lo, high=hi, integer=is_int) for k, lo, hi, is_int in _METRIC_FIELDS}
    score_info = _compute_composite_score(metrics)
    record = {
        "id": str(payload.get("id") or f"out_{uuid.uuid4().hex[:12]}"), "data_tag": "[Observed]",
        "recorded_at": str(payload.get("recorded_at") or _now_iso()).strip(), "project_id": project_id,
        "work_id": work_id, "style_pack": str(payload.get("style_pack") or "unknown").strip() or "unknown",
        "hook_variant": _normalize_hook_variant(payload.get("hook_variant")), "platform": platform,
        "metrics": metrics, "composite_score": score_info["composite_score"], "score_breakdown": score_info,
    }
    base_dir = Path(data_dir).expanduser().resolve()
    store = _store_path(base_dir)
    doc = _load_outcomes(store)
    doc["records"].append(record); doc["updated_at"] = _now_iso()
    _atomic_write_text(store, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    synced = _sync_project_learnings(base_dir, record) if sync_learnings else None
    return {**record, "store_path": str(store), "total_records": len(doc["records"]),
            "learnings_synced": synced is not None, "learnings_path": synced}


def _resolve_timeline_spans(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    spans, cursor = [], 0.0
    for idx, clip in enumerate(timeline or []):
        if not isinstance(clip, dict): continue
        speed = float(clip.get("speed") or 1.0)
        speed = speed if speed > 0 else 1.0
        if "timeline_start" in clip and "timeline_end" in clip: tl_s, tl_e = float(clip["timeline_start"]), float(clip["timeline_end"])
        elif "timelineStart" in clip and "timelineEnd" in clip: tl_s, tl_e = float(clip["timelineStart"]), float(clip["timelineEnd"])
        elif "at" in clip and "duration" in clip: tl_s, tl_e = float(clip["at"]), float(clip["at"]) + max(0.0, float(clip["duration"]))
        else: tl_s, tl_e = cursor, cursor + max(0.0, float(clip.get("end", 0.0)) - float(clip.get("start", 0.0))) / speed
        cursor = max(cursor, tl_e)
        cam, tr_in, tr_out = clip.get("camera"), clip.get("transitionIn") or clip.get("transition") or {}, clip.get("transitionOut") or {}
        spans.append({
            "id": str(clip.get("id") or f"clip_{idx + 1:03d}"), "tl_start": round(tl_s, 3), "tl_end": round(tl_e, 3),
            "duration": round(max(0.0, tl_e - tl_s), 3),
            "camera_mode": cam.get("mode", "static") if isinstance(cam, dict) else (str(cam) if cam else "static"),
            "transition_in": tr_in.get("type", "cut") if isinstance(tr_in, dict) else str(tr_in),
            "transition_out": tr_out.get("type", "cut") if isinstance(tr_out, dict) else str(tr_out),
            "audio_lead_ms": float(clip.get("audioLeadMs") or 0.0), "inline_text": str(clip.get("text") or "").strip(),
        })
    return spans


def diagnose_retention_dropoff(
    dropoff_sec: float, timeline: list[dict[str, Any]], layers: list[dict[str, Any]], *, hold_3s_pct: float | None = None
) -> dict[str, Any]:
    """Pinpoint active clip/layer at dropoff_sec and output Iraqi Arabic diagnostic fixes."""
    t = float(_finite_num(dropoff_sec, "dropoff_sec", low=0.0))  # type: ignore[arg-type]
    hold3 = _finite_num(hold_3s_pct, "hold_3s_pct", high=100.0)
    spans = _resolve_timeline_spans(timeline)
    total_sec = spans[-1]["tl_end"] if spans else 0.0
    active_clip = next((s for s in spans if s["tl_start"] <= t < s["tl_end"]), None) or (spans[-1] if spans and t >= spans[-1]["tl_start"] else None)
    active_layers = [ly for ly in (layers or []) if isinstance(ly, dict) and ly.get("enabled", True) is not False
                     and float(ly.get("start", 0.0)) <= t <= float(ly.get("end", 0.0))]
    text_layers = [ly for ly in active_layers if ly.get("type") in _TEXT_LAYER_TYPES or ly.get("track") in ("caption", "title")]
    primary_layer = text_layers[0] if text_layers else (active_layers[0] if active_layers else None)

    causes, actions = [], []
    if t < 3.0 or (hold3 is not None and hold3 < 32.0):
        causes.append({"code": "slow_hook", "severity": "high", "summary_ar": "بداية الهوك بطيئة بأول ٣ ثواني وما كسرت التصفح."})
        actions.append("بدّل أول ٢.٨ ثانية بهوك مباشر (كسر توقع أو نتيجة بصرية فورية) مع حركة punchIn بـ aeSnappy من الثانية 0.00.")
    if active_clip is not None:
        time_into = round(max(0.0, t - active_clip["tl_start"]), 3)
        nearby_vis = any(isinstance(ly, dict) and ly.get("track") != "caption"
                         and float(ly.get("start", -99.0)) > active_clip["tl_start"] + 0.25
                         and abs(float(ly.get("start", -99.0)) - t) <= 1.2 for ly in (layers or []))
        if active_clip["duration"] > STATIC_HOLD_LIMIT_SEC and active_clip["camera_mode"] == "static" and not nearby_vis:
            causes.append({"code": "static_shot_hold", "severity": "high",
                           "summary_ar": f"اللقطة {active_clip['id']} ثابتة لمدة {active_clip['duration']}ث بدون تغيير بصري أو حركة كاميرا."})
            actions.append(f"اكسر الثبات داخل {active_clip['id']} كل ٢.٠–٢.٥ ثانية عبر punchIn خفيف أو B-Roll/بطاقة بصرية بحركة Easy-In/Out.")
        near_in = active_clip["tl_start"] > 0.0 and time_into <= 0.65
        near_out = (active_clip["tl_end"] - t) <= 0.65 and active_clip["tl_end"] < total_sec
        if (near_in and active_clip["transition_in"] == "cut" and active_clip["audio_lead_ms"] <= 0) or (near_out and active_clip["transition_out"] == "cut"):
            causes.append({"code": "weak_transition", "severity": "medium", "summary_ar": "الانتقال يم نقطة الهبوط قطع جاف (Hard Cut) بدون تمهيد صوتي أو حركة."})
            actions.append("بدّل القطع الجاف بـ J-Cut صوتي (180–250ms) أو انتقال curtainWipe/whip ناعم يربط اللقطتين.")
    if not (text_layers or (active_clip and active_clip["inline_text"])):
        causes.append({"code": "missing_caption_cue", "severity": "high", "summary_ar": "ماكو نص أو كابشن ظاهر بلحظة الهبوط (أغلب جمهور الموبايل يشاهد بدون صوت بالبداية)."})
        actions.append("أضف كابشن عربي واضح بمنطقة الصدر (y=63% في 9:16) بكلمات مختصرة وتظليل كلمة مفتاحية.")
    elif text_layers and ((float(text_layers[0].get("end", 0.0)) - float(text_layers[0].get("start", 0.0))) > 3.5 or len(str(text_layers[0].get("text", ""))) > 90):
        causes.append({"code": "stale_or_dense_caption", "severity": "medium", "summary_ar": "النص الظاهر طويل أو ثابت أكثر من ٣.٥ ثواني مما يسبب ملل بصري."})
        actions.append("قسّم النص إلى جمل قصيرة (٣–٥ كلمات) مع تتابع حركة ناعم وتبديل بصري كل ٢ ثانية.")
    if not causes:
        causes.append({"code": "pacing_or_value_dip", "severity": "medium", "summary_ar": "تباطؤ بالإيقاع أو تأخر بتقديم الفائدة عند هذه النقطة."})
        actions.append("شد الإيقاع قبل نقطة الهبوط بثانية واحدة وقدّم دليل بصري جديد يرجّع الانتباه.")

    clip_id = active_clip["id"] if active_clip else None
    layer_id = str(primary_layer.get("id")) if primary_layer and primary_layer.get("id") is not None else None
    return {
        "data_tag": "[Observed]", "recommendations_tag": "[Modeled]", "dropoff_sec": t, "hold_3s_pct": hold3,
        "total_timeline_sec": round(total_sec, 3), "active_clip_id": clip_id, "active_clip": active_clip,
        "active_layer_id": layer_id, "active_layer_ids": [str(ly.get("id")) for ly in active_layers if ly.get("id") is not None],
        "root_causes": causes, "recommended_actions_ar": actions,
        "diagnosis_ar": f"هبوط الاحتفاظ عند الثانية {t:.2f} (اللقطة: {clip_id or 'غير محددة'}، الطبقة: {layer_id or 'لا يوجد نص نشط'}): " + " ".join(c["summary_ar"] for c in causes),
    }


def _rank_groups(records: list[dict[str, Any]], key_fn: Any, prior_mean: float, prior_w: float) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec.get("composite_score") is not None:
            buckets.setdefault(key_fn(rec), []).append(rec)
    rows = []
    for name, items in buckets.items():
        n = len(items)
        raw_mean = sum(float(r["composite_score"]) for r in items) / n
        bayes = (n * raw_mean + prior_w * prior_mean) / (n + prior_w) if (n + prior_w) > 0 else raw_mean
        avg = lambda f: (round(sum(v) / len(v), 2) if (v := [float(r["metrics"][f]) for r in items if r.get("metrics", {}).get(f) is not None]) else None)
        views = [int(r["metrics"]["views"]) for r in items if r.get("metrics", {}).get("views") is not None]
        cod = [int(r["metrics"]["cod_orders_iraq"]) for r in items if r.get("metrics", {}).get("cod_orders_iraq") is not None]
        rows.append({
            "key": name, "data_tag": "[Observed]", "sample_count": n, "raw_mean_score": round(raw_mean, 2),
            "bayesian_score": round(bayes, 2), "confidence_tier": "high" if n >= 5 else ("medium" if n >= 2 else "low"),
            "avg_hold_3s_pct": avg("hold_3s_pct"), "avg_watch_50_pct": avg("watch_50_pct"),
            "avg_ctr_pct": avg("ctr_pct"), "avg_roas": avg("roas"),
            "total_views": sum(views) if views else None, "total_cod_orders_iraq": sum(cod) if cod else None,
        })
    rows.sort(key=lambda r: (r["bayesian_score"], r["sample_count"], r["raw_mean_score"]), reverse=True)
    for idx, row in enumerate(rows, start=1): row["rank"] = idx
    return rows


def get_style_performance_leaderboard(data_dir: Path | str, *, min_prior_weight: float = 2.0) -> dict[str, Any]:
    """Compute Bayesian-smoothed Style Pack & Hook Variant rankings from [Observed] outcomes."""
    prior_w = float(_finite_num(min_prior_weight, "min_prior_weight", low=0.0))  # type: ignore[arg-type]
    store = _store_path(data_dir)
    records = _load_outcomes(store).get("records", [])
    scored = [r for r in records if r.get("composite_score") is not None]
    prior_mean = round(sum(float(r["composite_score"]) for r in scored) / len(scored), 2) if scored else 50.0
    style_board = _rank_groups(scored, lambda r: str(r.get("style_pack") or "unknown"), prior_mean, prior_w)
    hook_board = _rank_groups(scored, lambda r: str(r.get("hook_variant") or "none"), prior_mean, prior_w)
    combo_board = _rank_groups(scored, lambda r: f"{r.get('style_pack') or 'unknown'}::{r.get('hook_variant') or 'none'}", prior_mean, prior_w)
    best_style, best_hook = (style_board[0]["key"] if style_board else None), (hook_board[0]["key"] if hook_board else None)
    return {
        "data_tag": "[Observed]", "store_path": str(store), "total_records": len(records),
        "scored_records": len(scored), "prior_mean_score": prior_mean, "min_prior_weight": prior_w,
        "best_style_pack": best_style, "best_hook_variant": best_hook,
        "style_packs": style_board, "hook_variants": hook_board, "style_hook_combos": combo_board,
        "summary_ar": (f"أفضل ستايل مرصود حالياً: {best_style}، وأفضل هوك: {best_hook} (بناءً على {len(scored)} نتيجة [Observed] وتنعيم بايزي m={prior_w})."
                       if scored else "بعد ماكو نتائج حملات [Observed] مسجلة للمقارنة."),
    }
