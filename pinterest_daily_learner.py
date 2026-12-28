#!/usr/bin/env python3
"""Official Public Pinterest RSS Video Discovery & Deduplication Helper for Sadeq Studio.

Uses ONLY public unauthenticated Pinterest RSS feeds (`https://www.pinterest.com/<user>/feed.rss`
or `https://www.pinterest.com/<user>/<board>.rss`) and public pin page video checks —
never bypasses login walls, paywalls, or CAPTCHAs.

Stores state strictly under `<SADEQ_DATA_DIR>/pinterest-daily-logs/`:
- `pinterest_sources.json`: editable list of public Pinterest RSS feeds grouped by niche
  (Sadeq can append his own public Pinterest boards anytime!).
- `learned_pins.json`: deduplication ledger of learned & skipped pin IDs.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import html
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent

DEFAULT_SOURCES: list[dict[str, str]] = [
    {"niche": "editorial_motion", "label": "Olaxdigitals (Motion & Typography Reels)", "rss": "https://www.pinterest.com/olaxdigitals/feed.rss"},
    {"niche": "ui_3d_motion", "label": "Dribbble (UI/UX & 3D Motion)", "rss": "https://www.pinterest.com/dribbble/feed.rss"},
    {"niche": "luxury_realestate", "label": "Sotheby's International Realty (Luxury Tours)", "rss": "https://www.pinterest.com/sothebysrealty/feed.rss"},
    {"niche": "commercial_creative", "label": "Envato (Commercial, Fonts & Architecture Reels)", "rss": "https://www.pinterest.com/envato/feed.rss"},
    {"niche": "commercial_brand", "label": "Canva (Brand Motion & Social Ads)", "rss": "https://www.pinterest.com/canva/feed.rss"},
    {"niche": "creative_motion", "label": "Adobe (Creative Video & Motion)", "rss": "https://www.pinterest.com/adobe/feed.rss"},
    {"niche": "web_dark_luxury", "label": "MBN DEV (Dark Tech & Agency Reels)", "rss": "https://www.pinterest.com/mbndev/feed.rss"},
]

HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/xml, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("SADEQ_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    cfg = Path.home() / ".config" / "sadeq-studio" / "runtime.json"
    if cfg.is_file():
        try:
            raw = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("data_dir"):
                return Path(raw["data_dir"]).expanduser().resolve()
        except Exception:
            pass
    return (ROOT / "data").resolve()


def logs_dir(data_dir: Path | None = None) -> Path:
    d = (data_dir or resolve_data_dir()) / "pinterest-daily-logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_sources(data_dir: Path | None = None) -> list[dict[str, str]]:
    sp = logs_dir(data_dir) / "pinterest_sources.json"
    if not sp.is_file():
        sp.write_text(json.dumps({"sources": DEFAULT_SOURCES}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return list(DEFAULT_SOURCES)
    try:
        raw = json.loads(sp.read_text(encoding="utf-8"))
        items = raw.get("sources") if isinstance(raw, dict) else raw
        if isinstance(items, list) and items:
            return [x for x in items if isinstance(x, dict) and x.get("rss")]
    except Exception:
        pass
    return list(DEFAULT_SOURCES)


def load_ledger(data_dir: Path | None = None) -> dict:
    dd = data_dir or resolve_data_dir()
    lp = logs_dir(dd) / "learned_pins.json"
    if lp.is_file():
        try:
            raw = json.loads(lp.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw.setdefault("learned", {})
                raw.setdefault("skipped", {})
                return raw
        except Exception:
            pass
    return {"learned": {}, "skipped": {}, "updated_at": None}


def save_ledger(ledger: dict, data_dir: Path | None = None) -> Path:
    dd = data_dir or resolve_data_dir()
    lp = logs_dir(dd) / "learned_pins.json"
    ledger["updated_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return lp


def existing_style_pack_pins(data_dir: Path | None = None) -> set[str]:
    dd = data_dir or resolve_data_dir()
    sp_dir = dd / "style-packs"
    found: set[str] = set()
    if not sp_dir.is_dir():
        return found
    for f in sp_dir.glob("*.json"):
        try:
            txt = f.read_text(encoding="utf-8", errors="ignore")
            for pid in re.findall(r"pinterest\.com/pin/(\d{10,22})", txt):
                found.add(pid)
            for pid in re.findall(r'"pin_id"\s*:\s*"(\d{10,22})"', txt):
                found.add(pid)
        except Exception:
            continue
    return found


def fetch_rss_pins(rss_url: str, timeout: float = 12.0) -> list[str]:
    req = urllib.request.Request(rss_url, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            xml = r.read().decode("utf-8", "ignore")
        return list(dict.fromkeys(re.findall(r"/pin/(\d{10,22})/?", xml)))
    except Exception:
        return []


def probe_public_video_pin(pin_id: str, timeout: float = 12.0) -> dict:
    url = f"https://www.pinterest.com/pin/{pin_id}/"
    req = urllib.request.Request(url, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "ignore")
        vids = re.findall(r'https://v1\.pinimg\.com/videos/[^\s"\'\\<]+', body)
        title_m = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
        title = html.unescape(title_m.group(1)).strip() if title_m else f"Pinterest Video {pin_id}"
        title = re.sub(r"\s+", " ", title).strip()
        if title.endswith("| Pinterest"):
            title = title[: -len("| Pinterest")].strip()
        return {
            "pin_id": pin_id,
            "url": url,
            "has_video": bool(vids),
            "title": title[:90],
        }
    except Exception as exc:
        return {
            "pin_id": pin_id,
            "url": url,
            "has_video": False,
            "error": str(exc)[:140],
            "title": "",
        }


def slugify(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").lower()).strip("-")
    if len(s) < 4:
        s = fallback
    return s[:42].strip("-")


def discover_video_pins(
    *,
    count: int = 5,
    max_per_source: int = 2,
    max_probes: int = 45,
    data_dir: Path | None = None,
) -> dict:
    dd = data_dir or resolve_data_dir()
    sources = load_sources(dd)
    ledger = load_ledger(dd)
    known = set(ledger.get("learned", {}).keys()) | set(ledger.get("skipped", {}).keys()) | existing_style_pack_pins(dd)

    # Rotate source order by day-of-year so each day starts on a fresh niche!
    day_idx = dt.datetime.now().timetuple().tm_yday
    rotated = sources[day_idx % len(sources) :] + sources[: day_idx % len(sources)]

    # Fetch RSS feeds in parallel
    rss_pins: dict[str, list[str]] = {}
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(rotated)))) as pool:
        futs = {pool.submit(fetch_rss_pins, src["rss"]): src for src in rotated}
        for fut in as_completed(futs):
            src = futs[fut]
            rss_pins[src["rss"]] = [p for p in fut.result() if p not in known]

    # Round-robin interleave candidates across all niches for maximum daily diversity
    interleaved: list[tuple[dict, str]] = []
    seen_cands: set[str] = set()
    max_len = max((len(v) for v in rss_pins.values()), default=0)
    for idx in range(max_len):
        for src in rotated:
            pins = rss_pins.get(src["rss"]) or []
            if idx < len(pins):
                pid = pins[idx]
                if pid not in seen_cands:
                    seen_cands.add(pid)
                    interleaved.append((src, pid))

    picked: list[dict] = []
    per_source_count: dict[str, int] = {}
    probed = 0
    skipped_now = 0
    today = dt.datetime.now().strftime("%Y-%m-%d")

    # Probe in small parallel batches to stay fast and polite
    batch_size = 6
    cursor = 0
    while len(picked) < count and cursor < len(interleaved) and probed < max_probes:
        batch = []
        while len(batch) < batch_size and cursor < len(interleaved) and probed < max_probes:
            src, pid = interleaved[cursor]
            cursor += 1
            if per_source_count.get(src["rss"], 0) >= max_per_source:
                continue
            batch.append((src, pid))
            probed += 1
        if not batch:
            break

        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futs = {pool.submit(probe_public_video_pin, pid): (src, pid) for src, pid in batch}
            results = []
            for fut in as_completed(futs):
                src, pid = futs[fut]
                results.append((src, pid, fut.result()))

        # Preserve niche diversity order
        order_map = {pid: i for i, (_, pid) in enumerate(batch)}
        results.sort(key=lambda item: order_map.get(item[1], 999))

        for src, pid, info in results:
            if len(picked) >= count:
                break
            if per_source_count.get(src["rss"], 0) >= max_per_source:
                continue
            if info.get("has_video"):
                per_source_count[src["rss"]] = per_source_count.get(src["rss"], 0) + 1
                short_id = pid[-6:]
                title_clean = info.get("title") or f"Pin {short_id}"
                niche_tag = src.get("niche", "editorial")
                picked.append({
                    "pin_id": pid,
                    "url": info["url"],
                    "niche": niche_tag,
                    "source_label": src.get("label", ""),
                    "source_rss": src["rss"],
                    "title": title_clean,
                    "suggested_pack_id": f"custom-pin-{slugify(niche_tag + '-' + short_id, 'pin-' + short_id)}",
                    "suggested_name": f"Pin {niche_tag.replace('_', ' ').title()} · {title_clean[:44]}",
                    "discovered_date": today,
                })
            else:
                ledger["skipped"][pid] = {
                    "reason": info.get("error") or "no_video_stream",
                    "checked_at": today,
                    "source_rss": src["rss"],
                }
                skipped_now += 1

    # Fallback pass if strict `max_per_source` left us short of `count`
    if len(picked) < count and probed < max_probes:
        picked_ids = {p["pin_id"] for p in picked}
        skipped_ids = set(ledger["skipped"].keys())
        rem = [(src, pid) for src, pid in interleaved if pid not in picked_ids and pid not in skipped_ids]
        for src, pid in rem:
            if len(picked) >= count or probed >= max_probes:
                break
            probed += 1
            info = probe_public_video_pin(pid)
            if info.get("has_video"):
                short_id = pid[-6:]
                title_clean = info.get("title") or f"Pin {short_id}"
                niche_tag = src.get("niche", "editorial")
                picked.append({
                    "pin_id": pid,
                    "url": info["url"],
                    "niche": niche_tag,
                    "source_label": src.get("label", ""),
                    "source_rss": src["rss"],
                    "title": title_clean,
                    "suggested_pack_id": f"custom-pin-{slugify(niche_tag + '-' + short_id, 'pin-' + short_id)}",
                    "suggested_name": f"Pin {niche_tag.replace('_', ' ').title()} · {title_clean[:44]}",
                    "discovered_date": today,
                })
            else:
                ledger["skipped"][pid] = {
                    "reason": info.get("error") or "no_video_stream",
                    "checked_at": today,
                    "source_rss": src["rss"],
                }
                skipped_now += 1

    save_ledger(ledger, dd)
    return {
        "ok": True,
        "date": today,
        "requested": count,
        "found": len(picked),
        "probed": probed,
        "skipped_non_video": skipped_now,
        "sources_count": len(sources),
        "ledger_path": str(logs_dir(dd) / "learned_pins.json"),
        "sources_path": str(logs_dir(dd) / "pinterest_sources.json"),
        "picks": picked,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Discover fresh public Pinterest video pins via official RSS feeds.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    disc = sub.add_parser("discover", help="Discover N fresh public Pinterest video pins across niches")
    disc.add_argument("--count", type=int, default=5)
    disc.add_argument("--max-per-source", type=int, default=2)
    disc.add_argument("--max-probes", type=int, default=45)

    args = parser.parse_args(argv)
    if args.cmd == "discover":
        res = discover_video_pins(
            count=max(1, min(15, args.count)),
            max_per_source=max(1, min(5, args.max_per_source)),
            max_probes=max(5, min(80, args.max_probes)),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
