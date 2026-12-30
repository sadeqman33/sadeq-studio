"""Sadeq Studio — Interactive Scene Inspector backend helpers (pure Python stdlib)."""

from __future__ import annotations

from datetime import datetime, timezone
import html
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any

SCHEMA_VERSION = "sadeq.scene_overrides.v1"
ID_RE = re.compile(r"\A[a-zA-Z0-9_-]{1,64}\Z")
ALLOWED_HTML_SUFFIXES = frozenset({".html", ".htm"})
NON_PROJECT_DIRS = frozenset({"studio-media", "studio-memory", "style-packs", "trash", "cache"})

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_DUR_RE = re.compile(r'(?:data-duration\s*=\s*["\']|\b(?:const|let|var)\s+DURATION\s*=\s*)([0-9]+(?:\.[0-9]+)?)', re.I)
_FPS_RE = re.compile(r'(?:data-fps\s*=\s*["\']|\b(?:const|let|var)\s+FPS\s*=\s*)([0-9]+(?:\.[0-9]+)?)', re.I)
_FPS_HINT_RE = re.compile(r"(\d{2,3})\s*fps", re.I)
_W_RE = re.compile(r'(?:data-width\s*=\s*["\']|\b(?:const|let|var)\s+W\s*=\s*)(\d{3,4})')
_H_RE = re.compile(r'(?:data-height\s*=\s*["\']|\b(?:const|let|var)\s+H\s*=\s*)(\d{3,4})')
_HEAD_RE = re.compile(r"(<head\b[^>]*>)", re.I)
_BASE_RE = re.compile(r"<base\b[^>]*>", re.I)
_BODY_END_RE = re.compile(r"</body\s*>", re.I)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def validate_safe_id(value: str, label: str = "id") -> str:
    """Validate an identifier strictly against ``^[a-zA-Z0-9_-]{1,64}$``."""
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _clamp_float(value: Any, default: float, lo: float, hi: float, *, strict: bool = False) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        if strict:
            raise ValueError(f"Expected number, got bool: {value!r}")
        return default
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        if strict:
            raise ValueError(f"Invalid number: {value!r}") from exc
        return default
    if not math.isfinite(num):
        if strict:
            raise ValueError(f"Non-finite number: {value!r}")
        return default
    return max(lo, min(hi, num))


def resolve_scene_html_path(data_dir: Path, rel_path: str, *, must_exist: bool = False) -> Path:
    """Resolve ``rel_path`` strictly inside ``data_dir`` and require an HTML file."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        raise ValueError("Scene relative path must be a non-empty string")
    if "\\" in rel_path or rel_path.startswith("/"):
        raise ValueError(f"Absolute or backslash path rejected: {rel_path!r}")
    raw_rel = Path(rel_path)
    if raw_rel.is_absolute() or ".." in raw_rel.parts:
        raise ValueError(f"Path traversal rejected: {rel_path!r}")
    root = Path(data_dir).resolve()
    target = (root / raw_rel).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError(f"Resolved path escapes data_dir: {rel_path!r}")
    if target.suffix.lower() not in ALLOWED_HTML_SUFFIXES:
        raise ValueError(f"Scene path must point to an HTML file: {rel_path!r}")
    if must_exist and not target.is_file():
        raise FileNotFoundError(f"Scene HTML not found: {rel_path}")
    return target


def _overrides_path(data_dir: Path, pid: str, wid: str) -> Path:
    safe_pid, safe_wid = validate_safe_id(pid, "project_id"), validate_safe_id(wid, "work_id")
    root = Path(data_dir).resolve()
    target = (root / safe_pid / f"scene_overrides_{safe_wid}.json").resolve()
    if not target.is_relative_to(root):
        raise ValueError("Overrides path escapes data_dir")
    return target


def _normalize_overrides(
    pid: str, wid: str, raw: dict[str, Any] | None, *, strict: bool = False, updated_at: str | None = None
) -> dict[str, Any]:
    safe_pid, safe_wid = validate_safe_id(pid, "project_id"), validate_safe_id(wid, "work_id")
    src = raw if isinstance(raw, dict) else {}
    if isinstance(src.get("overrides"), dict) and "camera" not in src and "nodes" not in src:
        src = src["overrides"]

    cam_raw = src.get("camera")
    if strict and cam_raw is not None and not isinstance(cam_raw, dict):
        raise ValueError("camera must be an object")
    cam_in = cam_raw if isinstance(cam_raw, dict) else {}
    camera = {
        "zoomOffset": _clamp_float(cam_in.get("zoomOffset"), 0.0, -0.9, 4.0, strict=strict),
        "panX": _clamp_float(cam_in.get("panX"), 0.0, -5000.0, 5000.0, strict=strict),
        "panY": _clamp_float(cam_in.get("panY"), 0.0, -5000.0, 5000.0, strict=strict),
        "rollDeg": _clamp_float(cam_in.get("rollDeg"), 0.0, -180.0, 180.0, strict=strict),
    }

    nodes_raw = src.get("nodes")
    if strict and nodes_raw is not None and not isinstance(nodes_raw, dict):
        raise ValueError("nodes must be an object")
    nodes: dict[str, dict[str, Any]] = {}
    if isinstance(nodes_raw, dict):
        for raw_key, item in nodes_raw.items():
            key = str(raw_key).strip()[:80]
            if not key or not isinstance(item, dict):
                if strict:
                    raise ValueError(f"Invalid node entry: {raw_key!r}")
                continue
            text_val, color_val = item.get("text"), item.get("color")
            nodes[key] = {
                "label": (str(item.get("label") or key).strip()[:120] or key),
                "dx": _clamp_float(item.get("dx"), 0.0, -5000.0, 5000.0, strict=strict),
                "dy": _clamp_float(item.get("dy"), 0.0, -5000.0, 5000.0, strict=strict),
                "scale": _clamp_float(item.get("scale"), 1.0, 0.05, 10.0, strict=strict),
                "rotDeg": _clamp_float(item.get("rotDeg"), 0.0, -360.0, 360.0, strict=strict),
                "text": None if text_val is None else str(text_val)[:1000],
                "color": None if color_val in (None, "") else str(color_val).strip()[:40],
                "visible": bool(item.get("visible", True)),
            }

    stored_ts = src.get("updated_at")
    ts = updated_at or (stored_ts if isinstance(stored_ts, str) and stored_ts else _utc_now_iso())
    return {"schema": SCHEMA_VERSION, "project_id": safe_pid, "work_id": safe_wid, "updated_at": ts, "camera": camera, "nodes": nodes}


def load_scene_overrides(data_dir: Path, pid: str, wid: str) -> dict[str, Any]:
    """Load normalized scene overrides for ``(pid, wid)`` or return clean defaults."""
    path = _overrides_path(data_dir, pid, wid)
    if not path.is_file():
        return _normalize_overrides(pid, wid, None)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _normalize_overrides(pid, wid, None)
    return _normalize_overrides(pid, wid, loaded if isinstance(loaded, dict) else None)


def save_scene_overrides(data_dir: Path, pid: str, wid: str, overrides: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically save overrides to ``<data_dir>/<pid>/scene_overrides_<wid>.json``."""
    if not isinstance(overrides, dict):
        raise ValueError("overrides payload must be a JSON object")
    path = _overrides_path(data_dir, pid, wid)
    payload = _normalize_overrides(pid, wid, overrides, strict=True, updated_at=_utc_now_iso())
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".scene_ov_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return payload


def _is_ignored_scene_rel(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(p.startswith(".") or p == "node_modules" for p in parts):
        return True
    return any(p == "exports" and i + 3 < len(parts) and parts[i + 2] == "remotion" and parts[i + 3] == "bundle" for i, p in enumerate(parts))


def _parse_html_metadata(scene_path: Path) -> dict[str, Any]:
    try:
        raw = scene_path.read_bytes()[:65536].decode("utf-8", errors="ignore")
    except OSError:
        raw = ""
    title_m = _TITLE_RE.search(raw)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else scene_path.stem
    dur_m = _DUR_RE.search(raw)
    fps_m = _FPS_RE.search(raw) or _FPS_HINT_RE.search(scene_path.name) or _FPS_HINT_RE.search(title)
    w_m, h_m = _W_RE.search(raw), _H_RE.search(raw)
    return {
        "title": title or scene_path.stem, "duration": float(dur_m.group(1)) if dur_m else None,
        "fps": float(fps_m.group(1)) if fps_m else None,
        "width": int(w_m.group(1)) if w_m else 1080, "height": int(h_m.group(1)) if h_m else 1920,
    }


def _studio_media_key(path_str: str) -> str | None:
    norm = path_str.replace("\\", "/")
    idx = norm.find("studio-media/")
    tail = norm[idx + len("studio-media/"):].strip("/") if idx >= 0 else ""
    return tail.split("/")[0] if tail else None


def _load_project_index(root: Path) -> dict[str, dict[str, Any]]:
    projects: dict[str, dict[str, Any]] = {}
    for pj_path in sorted(root.glob("*/project.json")):
        dir_id = pj_path.parent.name
        if not pj_path.is_file() or not ID_RE.fullmatch(dir_id):
            continue
        try:
            data = json.loads(pj_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        pid = str(data.get("id") or dir_id)
        pid = pid if ID_RE.fullmatch(pid) else dir_id
        works = [w for w in (data.get("video_works") or []) if isinstance(w, dict) and w.get("id")]
        exports = [e for e in (data.get("exports") or []) if isinstance(e, dict)]
        assets = [a for a in (data.get("assets") or []) if isinstance(a, dict)]
        wid = str(data.get("active_work_id") or (works[0]["id"] if works else (exports[-1].get("work_id") if exports else "")) or "")

        media_keys, resolved_dirs = set(), set()
        for raw_p in [data.get("source"), *(a.get("path") for a in assets)]:
            if not isinstance(raw_p, str) or not raw_p.strip():
                continue
            mk = _studio_media_key(raw_p)
            if mk:
                media_keys.add(mk)
            p_obj = Path(raw_p)
            try:
                res = (p_obj if p_obj.is_absolute() else (root / p_obj)).resolve()
                resolved_dirs.add(res.parent if res.suffix else res)
            except OSError:
                pass

        latest = next((e for e in reversed(exports) if e.get("work_id") == wid), exports[-1] if exports else None)
        dur = (latest or {}).get("duration") or (max((float(a.get("duration") or 0) for a in assets), default=0.0) or None)
        fps = (latest or {}).get("fps") or (assets[0].get("fps") if assets else None)
        projects[pid] = {
            "project_id": pid, "dir_name": dir_id, "project_name": str(data.get("name") or pid),
            "work_id": wid, "duration": float(dur) if dur is not None else None,
            "fps": float(fps) if fps is not None else None, "media_keys": media_keys,
            "resolved_dirs": resolved_dirs, "exports_by_version": {str(e["version"]): e for e in exports if e.get("version")},
        }
    return projects


def discover_project_scenes(data_dir: Path, pid: str | None = None) -> list[dict[str, Any]]:
    """Discover editable HTML scenes under ``studio-media`` and project directories."""
    root = Path(data_dir).resolve()
    filter_pid = validate_safe_id(pid, "project_id") if pid is not None else None
    if not root.is_dir():
        return []
    projects = _load_project_index(root)
    candidates: list[tuple[int, Path, str | None]] = []
    seen: set[Path] = set()

    def _collect(base: Path, owner: str | None, prio_fn: Any) -> None:
        if not base.is_dir():
            return
        for html_file in sorted(base.rglob("*.html")):
            res = html_file.resolve()
            if html_file.is_file() and res.is_relative_to(root) and res not in seen:
                seen.add(res)
                candidates.append((prio_fn(res), res, owner))

    _collect(root / "studio-media", None, lambda _: 0)
    proj_dirs = [root / filter_pid] if filter_pid else [
        d for d in sorted(root.iterdir())
        if d.is_dir() and d.name not in NON_PROJECT_DIRS and not d.name.startswith(".") and ID_RE.fullmatch(d.name)
    ]
    for pdir in proj_dirs:
        _collect(pdir, pdir.name, lambda p: 2 if "exports" in p.relative_to(root).parts else 1)

    scenes: list[dict[str, Any]] = []
    for prio, scene_path, owner_dir in candidates:
        rel_posix = scene_path.relative_to(root).as_posix()
        if _is_ignored_scene_rel(rel_posix):
            continue
        if owner_dir:
            matched = projects.get(owner_dir) or next((p for p in projects.values() if p["dir_name"] == owner_dir), None)
        else:
            mk = _studio_media_key(rel_posix)
            matched = next((p for p in projects.values() if scene_path.parent in p["resolved_dirs"] or (mk and mk in p["media_keys"])), None)
        proj_id = matched["project_id"] if matched else (owner_dir or "")
        if filter_pid and proj_id != filter_pid:
            continue

        work_id = matched["work_id"] if matched else ""
        parts = rel_posix.split("/")
        exp_meta = matched["exports_by_version"].get(parts[2]) if (matched and len(parts) >= 3 and parts[1] == "exports") else None
        if exp_meta and exp_meta.get("work_id"):
            work_id = str(exp_meta["work_id"])
        meta = _parse_html_metadata(scene_path)
        duration = meta["duration"] or (exp_meta or {}).get("duration") or (matched or {}).get("duration") or 10.0
        fps = meta["fps"] or (exp_meta or {}).get("fps") or (matched or {}).get("fps") or 60.0
        has_ov = bool(proj_id and work_id and ID_RE.fullmatch(proj_id) and ID_RE.fullmatch(work_id)
                      and (root / proj_id / f"scene_overrides_{work_id}.json").is_file())
        mtime = scene_path.stat().st_mtime if scene_path.exists() else 0.0
        scenes.append({
            "project_id": proj_id, "work_id": work_id,
            "project_name": matched["project_name"] if matched else (proj_id or scene_path.parent.name),
            "duration": round(float(duration), 3), "fps": round(float(fps), 2),
            "width": meta["width"], "height": meta["height"], "title": meta["title"],
            "rel_path": rel_posix, "has_overrides": has_ov, "_sort": (prio, -mtime, rel_posix),
        })

    scenes.sort(key=lambda s: s["_sort"])
    for item in scenes:
        item.pop("_sort", None)
    return scenes


def _safe_json_for_script(data: Any) -> str:
    return (json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
            .replace("<!--", "<\\!--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


_BRIDGE_JS = (
    "(function(){if(window.__SADEQ_BRIDGE_INSTALLED)return;window.__SADEQ_BRIDGE_INSTALLED=true;"
    "var ov=__OVERRIDES_JSON__,curT=0,selId=null,rawSet=null,origDom=Object.create(null);window.__SADEQ_OVERRIDES=ov;"
    "function mkCv(id,z){var c=document.getElementById(id);if(!c){c=document.createElement('canvas');c.id=id;c.width=1080;c.height=1920;"
    "c.style.cssText='position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:'+z+';';(document.body||document.documentElement).appendChild(c);}return c;}"
    "function rootEl(){var s=document.getElementById('stage');if(s)return s;var a=document.querySelectorAll('canvas');"
    "for(var i=0;i<a.length;i++)if(a[i].id!=='__sadeq_node_layer'&&a[i].id!=='__sadeq_hud_layer')return a[i];return document.body;}"
    "function applyCam(){var r=rootEl();if(!r)return;var c=(ov&&ov.camera)||{},px=+c.panX||0,py=+c.panY||0,zm=1+(+c.zoomOffset||0),rl=+c.rollDeg||0;"
    "r.style.transformOrigin='50% 50%';r.style.transform=(px||py||zm!==1||rl)?'translate3d('+px+'px,'+py+'px,0) scale('+zm+') rotate('+rl+'deg)':'';}"
    "function applyNodesHud(){var nodes=(ov&&ov.nodes)||{},ly=mkCv('__sadeq_node_layer',2147483640),lc=ly.getContext('2d'),boxes=Object.create(null);"
    "lc.clearRect(0,0,ly.width,ly.height);Object.keys(nodes).forEach(function(id){var n=nodes[id];if(!n||typeof n!=='object')return;"
    "var dx=+n.dx||0,dy=+n.dy||0,sc=+n.scale||1,rot=+n.rotDeg||0,vis=n.visible!==false;"
    "var el=document.getElementById(id)||document.querySelector('[data-node-id=\"'+String(id).replace(/\"/g,'\\\\\"')+'\"]');"
    "if(el&&el.id!=='__sadeq_node_layer'&&el.id!=='__sadeq_hud_layer'){if(!origDom[id])origDom[id]={t:el.textContent,c:el.style.color,v:el.style.visibility};"
    "el.style.visibility=vis?(origDom[id].v||''):'hidden';el.textContent=(n.text!==null&&n.text!==undefined)?n.text:origDom[id].t;"
    "el.style.color=n.color?n.color:origDom[id].c;el.style.translate=(dx||dy)?(dx+'px '+dy+'px'):'';el.style.scale=sc!==1?String(sc):'';el.style.rotate=rot?(rot+'deg'):'';"
    "var r=el.getBoundingClientRect();boxes[id]={x:r.left+r.width/2,y:r.top+r.height/2,w:Math.max(84,r.width),h:Math.max(56,r.height),rot:rot};return;}"
    "var cx=540+dx,cy=960+dy,bw=420*sc,bh=120*sc;if(vis&&n.text){lc.save();lc.translate(cx,cy);lc.rotate(rot*Math.PI/180);lc.scale(sc,sc);"
    "lc.direction='rtl';lc.textAlign='center';lc.textBaseline='middle';lc.font='800 64px Bukra, Alexandria, StudioUI, sans-serif';"
    "var lns=String(n.text).split(/\\r?\\n/),mw=260;lns.forEach(function(ln){mw=Math.max(mw,lc.measureText(ln).width+64);});"
    "bw=mw*sc;bh=Math.max(108,lns.length*80+36)*sc;lc.shadowColor='rgba(0,0,0,0.68)';lc.shadowBlur=22;lc.shadowOffsetY=6;lc.fillStyle=n.color||'#F8FAFC';"
    "var sy=-((lns.length-1)*80)/2;lns.forEach(function(ln,i){lc.fillText(ln,0,sy+i*80);});lc.restore();}boxes[id]={x:cx,y:cy,w:bw,h:bh,rot:rot};});"
    "var hud=mkCv('__sadeq_hud_layer',2147483647),hc=hud.getContext('2d');hc.clearRect(0,0,hud.width,hud.height);if(!selId)return;"
    "if(selId==='__camera__'){hc.save();hc.strokeStyle='rgba(34,242,138,0.58)';hc.lineWidth=2;hc.setLineDash([12,10]);hc.strokeRect(26,26,1028,1868);"
    "hc.setLineDash([]);hc.beginPath();hc.moveTo(520,960);hc.lineTo(560,960);hc.moveTo(540,940);hc.lineTo(540,980);hc.stroke();hc.restore();return;}"
    "var b=boxes[selId];if(!b)return;hc.save();hc.translate(b.x,b.y);hc.rotate(b.rot*Math.PI/180);var hw=b.w/2,hh=b.h/2,k=22;"
    "hc.strokeStyle='rgba(255,122,69,0.9)';hc.lineWidth=2.5;hc.setLineDash([10,8]);hc.strokeRect(-hw,-hh,b.w,b.h);hc.setLineDash([]);hc.strokeStyle='#22F28A';hc.lineWidth=4;"
    "[[-1,-1],[1,-1],[-1,1],[1,1]].forEach(function(s){hc.beginPath();hc.moveTo(s[0]*hw,s[1]*(hh-k));hc.lineTo(s[0]*hw,s[1]*hh);hc.lineTo(s[0]*(hw-k),s[1]*hh);hc.stroke();});"
    "hc.strokeStyle='rgba(255,122,69,0.95)';hc.lineWidth=2;hc.beginPath();hc.moveTo(-18,0);hc.lineTo(18,0);hc.moveTo(0,-18);hc.lineTo(0,18);hc.stroke();hc.restore();}"
    "function applyAll(t){if(typeof t==='number'&&isFinite(t))curT=t;var res=rawSet?rawSet.call(window,curT):undefined,done=function(){applyCam();applyNodesHud();};"
    "return(res&&typeof res.then==='function')?res.then(function(v){done();return v;}):(done(),res);}"
    "function collectMeta(){var st=document.getElementById('stage'),r=rootEl(),w=+(st&&st.dataset&&st.dataset.width)||(r&&r.width)||1080,"
    "h=+(st&&st.dataset&&st.dataset.height)||(r&&r.height)||1920,dur=+(st&&st.dataset&&st.dataset.duration)||+window.__DURATION||0;"
    "if(!dur){var sc=document.querySelectorAll('script');for(var i=0;i<sc.length;i++){var m=(sc[i].textContent||'').match(/\\bDURATION\\s*=\\s*([0-9]+(?:\\.[0-9]+)?)/);if(m){dur=parseFloat(m[1]);break;}}}"
    "var nodes=[],seen=Object.create(null);document.querySelectorAll('[data-node-id],#stage [id^=\"layer-\"]').forEach(function(el){"
    "var nid=el.getAttribute('data-node-id')||el.id;if(!nid||seen[nid])return;seen[nid]=true;var txt=(el.textContent||'').trim();nodes.push({id:nid,label:txt?txt.slice(0,36):nid,text:txt||null});});"
    "var ovn=(ov&&ov.nodes)||{};Object.keys(ovn).forEach(function(nid){if(seen[nid])return;seen[nid]=true;nodes.push({id:nid,label:(ovn[nid]&&ovn[nid].label)||nid,text:ovn[nid]?ovn[nid].text:null});});"
    "return{duration:dur||10,width:w,height:h,nodes:nodes};}"
    "if(typeof window.__setTime==='function')rawSet=window.__setTime;"
    "try{Object.defineProperty(window,'__setTime',{configurable:true,get:function(){return applyAll;},set:function(fn){if(typeof fn==='function'&&fn!==applyAll){rawSet=fn;setTimeout(function(){applyAll(curT);if(window.__ready&&window.__ready.then)window.__ready.then(function(){applyAll(curT);});},0);}}});}catch(_){}"
    "window.addEventListener('message',function(ev){var d=ev&&ev.data;if(!d||typeof d!=='object')return;"
    "if(d.type==='setTime')applyAll(Number(d.time!==undefined?d.time:d.t)||0);"
    "else if(d.type==='setOverrides'){ov=d.overrides||ov;window.__SADEQ_OVERRIDES=ov;if(d.selectedNodeId!==undefined)selId=d.selectedNodeId;applyAll(curT);}"
    "else if(d.type==='selectNode'){selId=d.nodeId||null;applyNodesHud();}"
    "else if(d.type==='getMeta'&&ev.source&&ev.source.postMessage){var m=collectMeta();ev.source.postMessage({type:'meta',duration:m.duration,width:m.width,height:m.height,nodes:m.nodes},'*');}});"
    "function notify(){applyCam();applyNodesHud();if(window.parent&&window.parent!==window){var m=collectMeta();window.parent.postMessage({type:'meta',duration:m.duration,width:m.width,height:m.height,nodes:m.nodes},'*');}}"
    "if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',notify);else setTimeout(notify,0);})();"
)


def inject_inspector_bridge_html(html_src: str, overrides: dict[str, Any], *, base_href: str = "") -> str:
    """Inject optional ``<base href>`` inside ``<head>`` and the live bridge script before ``</body>``."""
    out = str(html_src)
    if base_href:
        base_tag = f'<base href="{html.escape(base_href, quote=True)}">'
        if _BASE_RE.search(out):
            out = _BASE_RE.sub(lambda _: base_tag, out, count=1)
        elif _HEAD_RE.search(out):
            out = _HEAD_RE.sub(lambda m: f"{m.group(1)}\n{base_tag}", out, count=1)
        else:
            out = f"<head>{base_tag}</head>\n{out}"
    safe_ov = _safe_json_for_script(overrides if isinstance(overrides, dict) else {})
    bridge = f'<script id="sadeq-inspector-bridge">\n{_BRIDGE_JS.replace("__OVERRIDES_JSON__", safe_ov)}\n</script>'
    if _BODY_END_RE.search(out):
        return _BODY_END_RE.sub(lambda m: f"{bridge}\n{m.group(0)}", out, count=1)
    return f"{out}\n{bridge}"
