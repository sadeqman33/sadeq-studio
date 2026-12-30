"""Sadeq Studio v0.29.0 — Visual Styles Curation & Codegen Approval Catalog.

Pure Python 3.13 stdlib module (zero numpy/cv2/PIL) aggregating built-in packs,
executable custom kits, pulled LoRA/reference styles awaiting visual approval,
learned visual tricks, and Sadeq's persisted decisions with <5ms mtime caching.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import style_packs

EXECUTABLE_CUSTOM_PACKS: set[str] = {
    "custom-royal-travertine-sanctuary",
    "custom-editorial-bento-pip",
    "custom-infinite-spatial-3d-canvas",
    "custom-finjan-brass-balance-live",
    "custom-zuhd-travertine-sapphire-live",
}
VALID_CURATION_DECISIONS: tuple[str, ...] = ("approved_for_codegen", "rejected", "pending_review")

_CATALOG_CACHE: dict[str, dict[str, Any]] = {}
_HEX_RE = re.compile(r"#([0-9a-fA-F]{6})\b")
_RGBA_RE = re.compile(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9.]+))?\s*\)")

# Curated 5-color palettes: (bg, surface, accent, secondary, ink)
_PRESET_PALETTES: dict[str, tuple[str, str, str, str, str]] = {
    "studio-wall-depth": ("#111318", "#1C2029", "#8FA8FF", "#D8D3C8", "#F5F3EE"),
    "editorial-spotlight": ("#161412", "#25211D", "#DFB877", "#EFE7DA", "#F7F3EC"),
    "podcast-rhythm": ("#171412", "#28211C", "#F0A854", "#F5DFC2", "#FAF4EB"),
    "glass-clarity": ("#0F151E", "#1B2635", "#6AD7F5", "#D7E8F5", "#F2F8FC"),
    "lounge-prestige": ("#151018", "#241B29", "#D9B382", "#B993C9", "#F8F2EC"),
    "tactile-story": ("#211B16", "#332922", "#D97A54", "#EFE4D3", "#FBF5EC"),
    "hairline-editorial": ("#141413", "#232220", "#C9B38C", "#ECEAE4", "#F6F5F0"),
    "documentary-depth": ("#121514", "#202624", "#D6A15C", "#9FB0A8", "#F4F2EC"),
    "device-showcase": ("#0D1119", "#182030", "#4DA3FF", "#9EC5FF", "#F3F7FF"),
    "realestate-speedramp": ("#0E141B", "#19232E", "#E8C47C", "#F4F1EA", "#FFFFFF"),
    "walktalk-gold-depth": ("#1C1915", "#2A251F", "#F5E6B8", "#D9B56F", "#F8F5EE"),
    "luxury-serif-authority": ("#141414", "#232220", "#D4B475", "#F4F0E8", "#FFFFFF"),
    "trick_01_cylinder_carousel": ("#14131B", "#232132", "#FF8A5B", "#9AD1FF", "#F8F6F2"),
    "trick_02_head_popout_nle": ("#241914", "#7B5339", "#DDD8B9", "#F4B860", "#FAF6EC"),
    "trick_03_dot_burst_prompt": ("#261B15", "#7F563A", "#F4F0D3", "#67E8F9", "#FFFDF4"),
    "trick_04_torn_paper_collage": ("#25271F", "#494B3B", "#D9CFA8", "#E05A47", "#F7F5EA"),
    "trick_05_helical_3d_ribbon": ("#0E131D", "#1A2438", "#60A5FA", "#E8C680", "#F4F8FF"),
    "trick_06_folder_bento_tablets": ("#1E261B", "#526448", "#F2E9C7", "#C68B59", "#FAF8EF"),
    "bento_ui": ("#2E3A2A", "#46583F", "#F9F2CB", "#C8A96B", "#FAF7EA"),
    "spatial_3d": ("#0C0E13", "#151B27", "#34B8FF", "#A78BFA", "#F8FBFF"),
    "luxury": ("#1B1218", "#2E1F29", "#E6C185", "#F3E8DA", "#FFF9F2"),
    "podcast": ("#141210", "#241E1A", "#D9A05B", "#F3ECE1", "#F7F2EA"),
    "kinetic_typo": ("#111113", "#202026", "#E63946", "#F4F4F0", "#FFFFFF"),
    "documentary": ("#14171A", "#22272D", "#D9B93B", "#E5E0D5", "#F5F3EE"),
    "tech_3d": ("#0B0F19", "#162033", "#5AC8FA", "#C4B5FD", "#F3F8FF"),
    "commercial": ("#131216", "#222029", "#E58E52", "#EFE6DC", "#F8F5F0"),
    "editorial": ("#151413", "#242220", "#CFA86E", "#EAE4D8", "#F6F3EC"),
    "visual_trick": ("#171622", "#262438", "#BDA7FF", "#5EEAD4", "#F4F5FA"),
}

_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bento_ui", ("bento", "pip", "dot_and_graph", "frameflow")),
    ("spatial_3d", ("spatial", "infinite", "radar_grid", "3d-canvas")),
    ("podcast", ("podcast", "interview", "finjan", "dotmatrix", "chess")),
    ("documentary", ("vox", "jazeera", "aj-arabi", "documentary", "news", "collage", "swiss")),
    ("kinetic_typo", ("kinetic", "typography", "speedramp")),
    ("tech_3d", ("device", "dribbble", "uiux", "driver", "tech", "glass")),
    ("luxury", ("sanctuary", "travertine", "luxury", "realestate", "sothebys", "lounge")),
    ("commercial", ("commercial", "brand", "dental", "dubai", "creative")),
)


def _hex_rgb(hx: str) -> tuple[int, int, int]:
    return int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)


def _luma(hx: str) -> float:
    r, g, b = _hex_rgb(hx)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _dist(a: str, b: str) -> float:
    ar, ag, ab = _hex_rgb(a)
    br, bg, bb = _hex_rgb(b)
    return ((ar - br) ** 2 + (ag - bg) ** 2 + (ab - bb) ** 2) ** 0.5


def _to_hex(val: Any, base_hex: str = "#12141A") -> str:
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if m := _HEX_RE.search(s):
        return f"#{m.group(1).upper()}"
    if not (rm := _RGBA_RE.search(s)):
        return ""
    r, g, b = int(rm.group(1)), int(rm.group(2)), int(rm.group(3))
    a = max(0.0, min(1.0, float(rm.group(4)) if rm.group(4) is not None else 1.0))
    br, bg, bb = _hex_rgb(base_hex)
    cl = lambda x: max(0, min(255, int(round(x))))
    return f"#{cl(r * a + br * (1 - a)):02X}{cl(g * a + bg * (1 - a)):02X}{cl(b * a + bb * (1 - a)):02X}"


def _detect_kit_module(raw: dict[str, Any]) -> str:
    if isinstance(raw.get("kit_module"), str) and raw["kit_module"].strip():
        return raw["kit_module"].strip()
    em = raw.get("extracted_metrics")
    if isinstance(em, dict):
        for val in em.values():
            if isinstance(val, dict) and isinstance(val.get("kit_module"), str) and val["kit_module"].strip():
                return val["kit_module"].strip()
    return ""


def _infer_family(raw: dict[str, Any], item_id: str, engine_tier: str) -> str:
    if engine_tier == "visual_trick":
        return "visual_trick"
    if isinstance(explicit := (raw.get("family") or raw.get("category")), str) and explicit.strip():
        return explicit.strip().lower().replace(" ", "_")
    em = raw.get("extracted_metrics") if isinstance(raw.get("extracted_metrics"), dict) else {}
    surf = raw.get("surface") if isinstance(raw.get("surface"), dict) else {}
    best = " ".join(str(b) for b in raw.get("best_for", [])) if isinstance(raw.get("best_for"), list) else ""
    for blob in (
        f"{item_id} {raw.get('name_en') or ''} {surf.get('mode') or ''}".lower(),
        f"{em.get('archetype') or ''} {em.get('mood') or ''} {best}".lower(),
    ):
        for fam, keys in _FAMILY_RULES:
            if any(k in blob for k in keys):
                return fam
    return "editorial"


def _normalize_palette(raw: dict[str, Any], item_id: str, family: str, engine_tier: str) -> dict[str, str]:
    pal_dict = lambda k: dict(zip(("bg", "surface", "accent", "secondary", "ink"), _PRESET_PALETTES.get(k, _PRESET_PALETTES["editorial"])))
    if engine_tier == "builtin_kit" and item_id in _PRESET_PALETTES:
        return pal_dict(item_id)
    if engine_tier == "visual_trick":
        base = pal_dict(item_id if item_id in _PRESET_PALETTES else "visual_trick")
        rp = raw.get("palette") if isinstance(raw.get("palette"), dict) else {}
        for k in ("bg", "surface", "accent", "secondary", "ink"):
            if hx := _to_hex(rp.get(k)):
                base[k] = hx
        if abs(_luma(base["ink"]) - _luma(base["bg"])) < 0.38:
            base["ink"] = "#F6F3EC" if _luma(base["bg"]) < 0.52 else "#16171C"
        return base

    fb = pal_dict(family)
    pd = raw.get("palette") if isinstance(raw.get("palette"), dict) else {}
    ep = raw.get("extracted_palette") if isinstance(raw.get("extracted_palette"), dict) else {}
    dp = raw.get("default_palette") if isinstance(raw.get("default_palette"), dict) else {}
    sf = raw.get("surface") if isinstance(raw.get("surface"), dict) else {}
    tp = raw.get("typography") if isinstance(raw.get("typography"), dict) else {}
    em = raw.get("extracted_metrics") if isinstance(raw.get("extracted_metrics"), dict) else {}

    bg = next((h for c in (pd.get("bg"), ep.get("p5_hex"), ep.get("brand_primary"), dp.get("brand_primary"), sf.get("tint")) if (h := _to_hex(c))), fb["bg"])
    if bg == "#000000":
        t = _to_hex(sf.get("tint"), "#121318")
        bg = "#121318" if not t or t == "#000000" else t
    surface = next((h for c in (pd.get("surface"), ep.get("paper_surface"), dp.get("paper_surface"), sf.get("tint"), ep.get("surface"), ep.get("brand_primary")) if (h := _to_hex(c, bg)) and _dist(h, bg) >= 18), "")
    if not surface:
        r, g, b = _hex_rgb(bg)
        d = 22 if _luma(bg) < 0.5 else -22
        surface = f"#{max(0,min(255,r+d)):02X}{max(0,min(255,g+d)):02X}{max(0,min(255,b+d)):02X}"
    accent = next((h for c in (pd.get("accent"), ep.get("primary_accent"), em.get("accent_hex"), dp.get("primary_accent"), sf.get("accent_color"), tp.get("accent_color")) if (h := _to_hex(c))), fb["accent"])
    if _dist(accent, bg) < 28:
        accent = fb["accent"]
    secondary = next((h for c in (pd.get("secondary"), ep.get("secondary_accent"), ep.get("p95_hex"), ep.get("paper_surface"), sf.get("brand_primary"), ep.get("brand_primary")) if (h := _to_hex(c, bg)) and _dist(h, bg) >= 24 and _dist(h, accent) >= 24), fb["secondary"])
    ink = next((h for c in (pd.get("ink"), ep.get("ink"), dp.get("ink"), tp.get("color"), sf.get("ink")) if (h := _to_hex(c))), fb["ink"])
    if abs(_luma(ink) - _luma(bg)) < 0.38:
        ink = "#F6F3EC" if _luma(bg) < 0.52 else "#16171C"
    return {"bg": bg, "surface": surface, "accent": accent, "secondary": secondary, "ink": ink}


def _extract_fonts(raw: dict[str, Any]) -> dict[str, str]:
    chains = raw.get("font_chains") if isinstance(raw.get("font_chains"), dict) else {}
    typo = raw.get("typography") if isinstance(raw.get("typography"), dict) else {}
    fraw = raw.get("fonts") if isinstance(raw.get("fonts"), dict) else {}
    out: dict[str, str] = {}
    for role, fb in (("display", "Alexandria"), ("caption", "Alexandria"), ("latin", "Montserrat")):
        val = fb
        for src in (fraw.get(role), chains.get(role), typo.get(f"{role}_font")):
            if isinstance(src, str) and src.strip():
                val = src.strip()
                break
            if isinstance(src, list) and (hit := next((s.strip() for s in src if isinstance(s, str) and s.strip()), "")):
                val = hit
                break
        out[role] = val
    return out


def _extract_asl(raw: dict[str, Any]) -> float | None:
    em = raw.get("extracted_metrics") if isinstance(raw.get("extracted_metrics"), dict) else {}
    gd = raw.get("pacing_guardrails") if isinstance(raw.get("pacing_guardrails"), dict) else {}
    for cand in (raw.get("target_asl_sec"), em.get("target_asl_sec"), em.get("asl_sec"), em.get("avg_shot_len_sec"), em.get("median_shot_sec"), gd.get("min_gap_between_cards_sec")):
        try:
            if (v := float(cand)) > 0:
                return round(v, 2)
        except (TypeError, ValueError):
            pass
    return None


def _load_decisions(data_dir: Path) -> dict[str, dict[str, Any]]:
    p = data_dir / "studio-memory" / "style_curation_decisions.json"
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw.get("decisions", raw) if isinstance(raw, dict) else {}
        return {
            sid: {"decision": d, "note": str(e.get("note") or "").strip(), "decided_at": str(e.get("decided_at") or "").strip(), "order": int(e.get("order") or 0)}
            for sid, e in (items.items() if isinstance(items, dict) else ())
            if isinstance(sid, str) and isinstance(e, dict) and (d := str(e.get("decision") or "").strip()) in VALID_CURATION_DECISIONS
        }
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}


def _cache_sig(data_dir: Path) -> tuple[Any, ...]:
    packs_dir, entries, dir_mtime = data_dir / "style-packs", [], -1
    if packs_dir.is_dir():
        try:
            dir_mtime = packs_dir.stat().st_mtime_ns
            with os.scandir(packs_dir) as it:
                for e in it:
                    if e.name.endswith(".json") and not e.name.startswith(".") and e.is_file():
                        st = e.stat()
                        entries.append((e.name, st.st_mtime_ns, st.st_size))
            entries.sort()
        except OSError:
            pass
    mem = data_dir / "studio-memory"
    fstat = lambda fn: ((st := (mem / fn).stat()).st_mtime_ns, st.st_size) if (mem / fn).is_file() else None
    return (dir_mtime, tuple(entries), fstat("learned_tricks_catalog.json"), fstat("style_curation_decisions.json"))


def _clone_catalog(doc: dict[str, Any]) -> dict[str, Any]:
    cp = lambda it: {**it, "palette": dict(it["palette"]), "fonts": dict(it["fonts"]), "signature_macros": list(it["signature_macros"]), "best_for": list(it["best_for"])}
    return {"summary": dict(doc["summary"]), "codegen_queue": [cp(x) for x in doc["codegen_queue"]], "items": [cp(x) for x in doc["items"]]}


def _normalize_item(raw: dict[str, Any], engine_tier: str, decisions: dict[str, dict[str, Any]], *, kit_override: str = "") -> dict[str, Any]:
    is_trick = engine_tier == "visual_trick"
    item_id = str((raw.get("trick_id") if is_trick else None) or raw.get("id") or "").strip()
    family = _infer_family(raw, item_id, engine_tier)
    saved = decisions.get(item_id)
    if is_trick:
        fn = str(raw.get("fn_name") or raw.get("recipe_js") or "").strip()
        score, cat, km = raw.get("best_score") or raw.get("latest_score"), str(raw.get("category") or "visual_trick").strip(), (kit_override or "studio_tricks_kit.js")
        ref = str(raw.get("source_ref") or raw.get("source_url") or "").strip()
        return {
            "id": item_id, "name_ar": str(raw.get("title_ar") or raw.get("name_ar") or item_id).strip(),
            "name_en": str(raw.get("title_en") or raw.get("name_en") or item_id).strip(),
            "summary_ar": str(raw.get("summary_ar") or (f"خدعة بصرية مدرّبة ({round(float(score), 1)}%) · جاهزة داخل {km}" if score is not None else f"خدعة بصرية جاهزة داخل {km}")).strip(),
            "engine_tier": "visual_trick", "family": "visual_trick", "origin": km, "source_url": ref,
            "palette": _normalize_palette(raw, item_id, "visual_trick", "visual_trick"),
            "fonts": {"display": "Alexandria", "caption": "Alexandria", "latin": "Montserrat"},
            "target_asl_sec": 2.4, "transition": "z_depth_layer",
            "signature_macros": [p.strip() for p in fn.split("+") if p.strip()] if fn else [item_id],
            "best_for": [cat, "60fps_shutter", "visual_trick"],
            "curation_status": saved["decision"] if saved else "ready", "curation_note": saved["note"] if saved else "",
            "decided_at": saved["decided_at"] if saved else "", "kit_module": km, "fps": 60, "mood": cat,
            "score": round(float(score), 2) if score is not None else None,
            "source_platform": "instagram" if "instagram.com" in ref else "studio_kit",
        }
    motion = raw.get("motion") if isinstance(raw.get("motion"), dict) else {}
    tr = motion.get("default_transition") if isinstance(motion.get("default_transition"), dict) else {}
    em = raw.get("extracted_metrics") if isinstance(raw.get("extracted_metrics"), dict) else {}
    si = raw.get("source_info") if isinstance(raw.get("source_info"), dict) else {}
    grade = raw.get("color_grade") if isinstance(raw.get("color_grade"), dict) else {}
    fps_v = em.get("fps") or (em.get("video", {}).get("fps") if isinstance(em.get("video"), dict) else None)
    platform = str(si.get("platform") or "").strip()
    origin = str(raw.get("origin") or ("builtin" if engine_tier == "builtin_kit" else "custom_user")).strip()
    if platform and origin in ("reference_gateway", "custom_user"):
        origin = platform
    src_url = next((c.strip() for c in (raw.get("source_url"), raw.get("source_ref"), si.get("url"), si.get("source_url")) if isinstance(c, str) and c.strip()), "")
    return {
        "id": item_id, "name_ar": str(raw.get("name_ar") or raw.get("name_en") or item_id).strip(),
        "name_en": str(raw.get("name_en") or raw.get("name_ar") or item_id).strip(),
        "summary_ar": str(raw.get("summary_ar") or raw.get("summary_en") or "").strip(),
        "engine_tier": engine_tier, "family": family, "origin": origin, "source_url": src_url,
        "palette": _normalize_palette(raw, item_id, family, engine_tier), "fonts": _extract_fonts(raw),
        "target_asl_sec": _extract_asl(raw), "transition": str(tr.get("type") or raw.get("default_transition") or "cut").strip(),
        "signature_macros": [str(m).strip() for m in raw.get("signature_macros", []) if str(m).strip()][:8] if isinstance(raw.get("signature_macros"), list) else [],
        "best_for": [str(b).strip() for b in raw.get("best_for", []) if str(b).strip()][:8] if isinstance(raw.get("best_for"), list) else [],
        "curation_status": saved["decision"] if saved else ("pending_review" if engine_tier == "pulled_lora_pending_code" else "ready"),
        "curation_note": saved["note"] if saved else "", "decided_at": saved["decided_at"] if saved else "",
        "kit_module": _detect_kit_module(raw), "fps": int(round(float(fps_v))) if fps_v else None,
        "mood": str(em.get("mood") or grade.get("preset") or "").strip(), "source_platform": platform,
    }


def invalidate_catalog_cache(data_dir: Path | str | None = None) -> None:
    """Clear the in-memory curation catalog cache (all dirs or one specific `data_dir`)."""
    _CATALOG_CACHE.clear() if data_dir is None else _CATALOG_CACHE.pop(str(Path(data_dir).expanduser().resolve()), None)


def build_styles_curation_catalog(data_dir: Path | str, *, bypass_cache: bool = False) -> dict[str, Any]:
    """Build or serve mtime-cached visual styles curation catalog (<5ms on cache hit)."""
    root = Path(data_dir).expanduser().resolve()
    key, sig = str(root), _cache_sig(root)
    if not bypass_cache and (cached := _CATALOG_CACHE.get(key)) is not None and cached["sig"] == sig:
        return _clone_catalog(cached["data"])

    decisions, items = _load_decisions(root), []
    bdefs = getattr(style_packs, "_PACK_DEFINITIONS", {})
    for row in style_packs.list_style_packs(include_details=True):
        items.append(_normalize_item({**bdefs.get(row["id"], {}), **row}, "builtin_kit", decisions))

    if (packs_dir := root / "style-packs").is_dir():
        builtin_ids, seen = set(style_packs.STYLE_PACK_IDS), set()
        for path in sorted(packs_dir.glob("*.json"), key=lambda p: p.name.casefold()):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(raw, dict) or not (pid := str(raw.get("id") or path.stem).strip()) or pid in builtin_ids or pid in seen:
                continue
            seen.add(pid)
            raw_obj = {**raw, "id": pid}
            tier = "executable_custom_kit" if (pid in EXECUTABLE_CUSTOM_PACKS or _detect_kit_module(raw_obj)) else "pulled_lora_pending_code"
            items.append(_normalize_item(raw_obj, tier, decisions))

    if (tp := root / "studio-memory" / "learned_tricks_catalog.json").is_file():
        try:
            tdata = json.loads(tp.read_text(encoding="utf-8"))
            km = str(tdata.get("kit_module") or "studio_tricks_kit.js").strip() if isinstance(tdata, dict) else "studio_tricks_kit.js"
            for tr in (tdata.get("tricks") or [] if isinstance(tdata, dict) else []):
                if isinstance(tr, dict) and (tr.get("trick_id") or tr.get("id")):
                    items.append(_normalize_item(tr, "visual_trick", decisions, kit_override=km))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    approved = sorted((it for it in items if it["curation_status"] == "approved_for_codegen"), key=lambda it: (decisions.get(it["id"], {}).get("order", 0), it.get("decided_at") or "", it["id"]))
    cnt = lambda tier: sum(1 for it in items if it["engine_tier"] == tier)
    b_n, e_n, p_n, t_n = cnt("builtin_kit"), cnt("executable_custom_kit"), cnt("pulled_lora_pending_code"), cnt("visual_trick")
    doc: dict[str, Any] = {
        "summary": {
            "total_items": len(items), "total_styles": b_n + e_n + p_n, "builtin_count": b_n,
            "executable_custom_count": e_n, "pulled_pending_code_count": p_n, "visual_tricks_count": t_n,
            "approved_for_codegen_count": len(approved),
            "rejected_count": sum(1 for it in items if it["curation_status"] == "rejected"),
            "pending_review_count": sum(1 for it in items if it["curation_status"] == "pending_review"),
        },
        "codegen_queue": approved, "items": items,
    }
    _CATALOG_CACHE[key] = {"sig": sig, "data": doc}
    return _clone_catalog(doc)


def set_style_curation_decision(
    data_dir: Path | str, style_id: str, decision: str, note: str = "", *, sync_taste_memory: bool = True
) -> dict[str, Any]:
    """Validate and atomically persist Sadeq's curation decision, invalidating cache."""
    sid, dec = str(style_id or "").strip(), str(decision or "").strip()
    if not sid:
        raise ValueError("style_id must be a non-empty string")
    if dec not in VALID_CURATION_DECISIONS:
        raise ValueError(f"Invalid decision {decision!r}; expected one of {VALID_CURATION_DECISIONS}")

    root = Path(data_dir).expanduser().resolve()
    mem_dir = root / "studio-memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    target, existing = mem_dir / "style_curation_decisions.json", _load_decisions(root)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    clean_note = str(note or "").strip()
    existing[sid] = {
        "decision": dec, "note": clean_note, "decided_at": now_iso,
        "order": max((int(v.get("order") or 0) for v in existing.values()), default=0) + 1,
    }
    payload = json.dumps({"schema_version": "sadeq.style_curation.v1", "updated_at": now_iso, "decisions": existing}, ensure_ascii=False, indent=2) + "\n"
    tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=str(mem_dir), prefix=".style_curation.", suffix=".tmp", delete=False) as fh:
            tmp = fh.name
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        tmp = None
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)

    invalidate_catalog_cache(root)
    if sync_taste_memory and clean_note and dec in ("approved_for_codegen", "rejected"):
        try:
            import studio_taste_memory
            studio_taste_memory.record_feedback(
                kind="approved" if dec == "approved_for_codegen" else "rejected", category="style_curation",
                quote_ar=clean_note, rule_ar=f"[{sid}] ({dec}): {clean_note}",
                rule_en=f"Style curation {dec} for {sid}: {clean_note}", data_dir=root,
            )
        except Exception:
            pass

    catalog = build_styles_curation_catalog(root)
    return {"ok": True, "style_id": sid, "decision": dec, "note": clean_note, "decided_at": now_iso, "item": next((it for it in catalog["items"] if it["id"] == sid), None), "summary": catalog["summary"], "codegen_queue": catalog["codegen_queue"]}


def get_codegen_queue(data_dir: Path | str) -> list[dict[str, Any]]:
    """Return ordered list of styles Sadeq approved for codegen (`approved_for_codegen`)."""
    return list(build_styles_curation_catalog(data_dir)["codegen_queue"])
