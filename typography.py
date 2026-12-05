"""Local configurable typography & dynamic font registry. Font files are never distributed."""
from __future__ import annotations

import os
import re
import struct
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Iterable

# --- Backward-compatible module constants (preserved for all existing callers & tests) ---
FONT_DIR = Path(os.environ.get('SADEQ_FONT_DIR', str(Path.home() / 'Library/Fonts'))).expanduser()
FONTS = {
    'Hacen Beirut': Path(os.environ.get('SADEQ_FONT_HACEN', str(FONT_DIR / 'Hacen Beirut.ttf'))).expanduser(),
    'Alexandria': Path(os.environ.get('SADEQ_FONT_ALEXANDRIA', str(FONT_DIR / 'Alexandria-VariableFont_wght.ttf'))).expanduser(),
}

SUPPORTED_EXTENSIONS = {'.ttf', '.otf', '.woff2', '.ttc'}
WEB_FACE_EXTENSIONS = {'.ttf', '.otf', '.woff2'}

WEIGHT_NAME_TO_NUM = {
    'thin': 100,
    'hairline': 100,
    'extralight': 200,
    'ultralight': 200,
    'light': 300,
    'regular': 400,
    'normal': 400,
    'book': 400,
    'medium': 500,
    'semibold': 600,
    'demibold': 600,
    'bold': 700,
    'extrabold': 800,
    'ultrabold': 800,
    'heavy': 800,
    'black': 900,
    'ultrablack': 900,
}

WEIGHT_NUM_TO_NAME = {
    100: 'Thin',
    200: 'ExtraLight',
    300: 'Light',
    400: 'Regular',
    500: 'Medium',
    600: 'SemiBold',
    700: 'Bold',
    800: 'ExtraBold',
    900: 'Black',
}

# Canonical family names & known aliases (Arabic + English local fonts on macOS).
KNOWN_ARABIC_FAMILIES = {
    'Alexandria',
    'Noto Sans Arabic',
    'Noto Kufi Arabic',
    'Cairo',
    'Almarai',
    'Hacen Beirut',
    'Kufam',
    'Rakkas',
    'DIN Next LT Arabic',
    '29LT Bukra',
    'IBM Plex Sans Arabic',
    'Readex Pro',
    'Amiri',
    'Tajawal',
    'Reem Kufi',
    'Aref Ruqaa',
    'Baghdad',
    'Damascus',
    'Diwan Kufi',
    'Diwan Thuluth',
    'Geeza Pro',
    'Beirut',
    'Farah',
    'Muna',
    'Nadeem',
    'Sana',
}

FAMILY_ALIASES = {
    'alexandria': 'Alexandria',
    'notosansarabic': 'Noto Sans Arabic',
    'notokufiarabic': 'Noto Kufi Arabic',
    'cairo': 'Cairo',
    'almarai': 'Almarai',
    'hacenbeirut': 'Hacen Beirut',
    'kufam': 'Kufam',
    'rakkas': 'Rakkas',
    'dinnextltarabic': 'DIN Next LT Arabic',
    '29ltbukra': '29LT Bukra',
    'montserrat': 'Montserrat',
    'poppins': 'Poppins',
    'gildadisplay': 'Gilda Display',
    'golostext': 'Golos Text',
    'geezapro': 'Geeza Pro',
    'diwankufi': 'Diwan Kufi',
    'diwanthuluth': 'Diwan Thuluth',
    'couriernew': 'Courier New',
    'ibmplexsansarabic': 'IBM Plex Sans Arabic',
    'readexpro': 'Readex Pro',
    'amiri': 'Amiri',
    'tajawal': 'Tajawal',
}

# Ordered longest-first so "extrabold" matches before "bold", "extralight" before "light".
_WEIGHT_TOKENS_ORDERED = (
    ('extralight', 200),
    ('ultralight', 200),
    ('extrabold', 800),
    ('ultrabold', 800),
    ('semibold', 600),
    ('demibold', 600),
    ('hairline', 100),
    ('thin', 100),
    ('light', 300),
    ('regular', 400),
    ('medium', 500),
    ('bold', 700),
    ('heavy', 800),
    ('black', 900),
)

_FILENAME_PREFIX_RE = re.compile(
    r'^(?:arbfonts|alfont_com|alfont|fonnts\.com|fontspring[-_ ]demo)[-_ ]+',
    re.IGNORECASE,
)

_FONT_CACHE: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}


def _norm_key(name: str) -> str:
    return re.sub(r'[^a-z0-9\u0600-\u06ff]+', '', str(name or '').casefold())


def _canonical_family(raw_name: str) -> str:
    cleaned = ' '.join(str(raw_name or '').replace('_', ' ').split()).strip()
    if not cleaned:
        return ''
    key = _norm_key(cleaned)
    if key in FAMILY_ALIASES:
        return FAMILY_ALIASES[key]
    return cleaned


def _parse_weight_value(weight: Any) -> int | None:
    if weight is None:
        return None
    if isinstance(weight, bool):
        return None
    if isinstance(weight, (int, float)):
        val = int(round(weight))
        return max(100, min(900, val))
    text = _norm_key(str(weight))
    if text.isdigit():
        return max(100, min(900, int(text)))
    if text in WEIGHT_NAME_TO_NUM:
        return WEIGHT_NAME_TO_NUM[text]
    for tok, num in _WEIGHT_TOKENS_ORDERED:
        if tok in text:
            return num
    return None


def _weight_label(weight: int) -> str:
    snapped = max(100, min(900, int(round(weight / 100.0) * 100)))
    return WEIGHT_NUM_TO_NAME.get(snapped, 'Regular')


def _font_format(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == '.otf':
        return 'opentype'
    if ext == '.woff2':
        return 'woff2'
    return 'truetype'


def _read_sfnt_metadata(path: Path) -> dict[str, Any] | None:
    """Fast, zero-dependency SFNT (TTF/OTF) header + name/OS/2/fvar reader."""
    ext = path.suffix.lower()
    if ext not in ('.ttf', '.otf'):
        return None
    try:
        with path.open('rb') as fh:
            header = fh.read(12)
            if len(header) < 12:
                return None
            sfnt_version, num_tables = struct.unpack('>4sH', header[:6])
            if sfnt_version not in (b'\x00\x01\x00\x00', b'OTTO', b'true'):
                return None
            if num_tables <= 0 or num_tables > 256:
                return None
            dir_bytes = fh.read(num_tables * 16)
            if len(dir_bytes) < num_tables * 16:
                return None
            tables: dict[bytes, tuple[int, int]] = {}
            for i in range(num_tables):
                tag, _, offset, length = struct.unpack_from('>4sIII', dir_bytes, i * 16)
                tables[tag] = (offset, length)

            is_variable = b'fvar' in tables
            weight_min, weight_max = (100, 900) if is_variable else (400, 400)
            if is_variable:
                fvar_off, fvar_len = tables[b'fvar']
                if fvar_len >= 16:
                    fh.seek(fvar_off)
                    fvar_hdr = fh.read(min(fvar_len, 512))
                    if len(fvar_hdr) >= 16:
                        _, _, axes_off, _, axis_count, axis_size = struct.unpack_from('>HHHHHH', fvar_hdr, 0)
                        for ai in range(min(axis_count, 16)):
                            pos = axes_off + ai * axis_size
                            if pos + 16 > len(fvar_hdr):
                                break
                            axis_tag = fvar_hdr[pos:pos + 4]
                            if axis_tag == b'wght':
                                min_fix, _, max_fix = struct.unpack_from('>iii', fvar_hdr, pos + 4)
                                weight_min = max(100, min(900, int(round(min_fix / 65536.0))))
                                weight_max = max(weight_min, min(900, int(round(max_fix / 65536.0))))
                                break

            weight: int | None = None
            italic = False
            arabic_bit = False
            if b'OS/2' in tables:
                os2_off, os2_len = tables[b'OS/2']
                if os2_len >= 64:
                    fh.seek(os2_off)
                    os2 = fh.read(min(os2_len, 96))
                    if len(os2) >= 64:
                        w_raw = struct.unpack_from('>H', os2, 4)[0]
                        if 1 <= w_raw <= 1000:
                            weight = max(100, min(900, int(w_raw)))
                        ur1 = struct.unpack_from('>I', os2, 42)[0]
                        arabic_bit = bool(ur1 & (1 << 13))
                        fs_selection = struct.unpack_from('>H', os2, 62)[0]
                        italic = bool(fs_selection & 0x0001)

            names: dict[int, str] = {}
            if b'name' in tables:
                name_off, name_len = tables[b'name']
                if 6 <= name_len <= 1_048_576:
                    fh.seek(name_off)
                    name_data = fh.read(name_len)
                    if len(name_data) >= 6:
                        _, count, str_offset = struct.unpack_from('>HHH', name_data, 0)
                        for i in range(min(count, 512)):
                            roff = 6 + i * 12
                            if roff + 12 > len(name_data):
                                break
                            pid, eid, lid, nid, length, offset = struct.unpack_from('>HHHHHH', name_data, roff)
                            if nid not in (1, 2, 16, 17):
                                continue
                            s_start = str_offset + offset
                            s_end = s_start + length
                            if s_end > len(name_data):
                                continue
                            raw_s = name_data[s_start:s_end]
                            decoded = None
                            try:
                                if pid in (0, 3):
                                    decoded = raw_s.decode('utf-16-be')
                                elif pid == 1 and eid == 0:
                                    decoded = raw_s.decode('mac_roman')
                            except Exception:
                                decoded = None
                            if decoded:
                                decoded = decoded.replace('\x00', '').strip()
                                if decoded and (nid not in names or (pid == 3 and lid == 0x0409)):
                                    names[nid] = decoded

            family = names.get(16) or names.get(1) or ''
            subfamily = names.get(17) or names.get(2) or ''
            sub_lower = subfamily.casefold()
            if 'italic' in sub_lower or 'oblique' in sub_lower:
                italic = True

            # Fix classic GDI weight-250 trick on Thin/ExtraLight static fonts.
            sub_weight = _parse_weight_value(subfamily)
            if not is_variable and sub_weight is not None:
                if weight is None or (weight == 250 and sub_weight in (100, 200)) or (weight == 400 and sub_weight != 400):
                    weight = sub_weight

            return {
                'family': family,
                'subfamily': subfamily,
                'weight': weight,
                'style': 'italic' if italic else 'normal',
                'variable': is_variable,
                'weight_min': weight_min,
                'weight_max': weight_max,
                'arabic': arabic_bit,
            }
    except OSError:
        return None


def _parse_filename_metadata(path: Path) -> dict[str, Any]:
    """Fallback metadata parser from filename conventions (also handles dummy test fonts)."""
    stem = path.stem
    cleaned = _FILENAME_PREFIX_RE.sub('', stem)
    # Remove trailing copy/version numbers like "-1", "-2", "_4"
    cleaned = re.sub(r'[-_ ]+\d+$', '', cleaned).strip()
    lower = cleaned.casefold()

    is_variable = ('variable' in lower) or ('wght' in lower)
    italic = ('italic' in lower) or ('oblique' in lower)

    # Strip variable suffix markers before extracting family name
    base = re.sub(r'[-_ ]*variablefont(?:[-_, ]*[a-z]+)*', '', cleaned, flags=re.IGNORECASE)
    base = re.sub(r'[-_ ]*variable\b', '', base, flags=re.IGNORECASE)
    base = re.sub(r'[-_ ]*(?:italic|oblique)\b', '', base, flags=re.IGNORECASE)

    weight: int | None = None
    # Check weight tokens at the end of filename (with or without separator, e.g. 29ltbukrabold)
    for tok, num in _WEIGHT_TOKENS_ORDERED:
        m = re.search(rf'(?:[-_ ]+|(?<=[a-z0-9])){tok}$', base, flags=re.IGNORECASE)
        if m:
            weight = num
            base = base[:m.start()].strip(' -_')
            break

    # Split camelCase like NotoKufiArabic -> Noto Kufi Arabic
    if ' ' not in base and '-' not in base and '_' not in base:
        spaced = re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', base)
        base = spaced
    else:
        base = re.sub(r'[-_]+', ' ', base)

    family = _canonical_family(base) or _canonical_family(stem)
    return {
        'family': family,
        'subfamily': _weight_label(weight or 400) + (' Italic' if italic else ''),
        'weight': weight or 400,
        'style': 'italic' if italic else 'normal',
        'variable': is_variable,
        'weight_min': 100 if is_variable else (weight or 400),
        'weight_max': 900 if is_variable else (weight or 400),
        'arabic': family in KNOWN_ARABIC_FAMILIES or 'arabic' in family.casefold() or 'kufi' in family.casefold() or 'naskh' in family.casefold(),
    }


def _inspect_font_file(path: Path) -> dict[str, Any]:
    fn_meta = _parse_filename_metadata(path)
    sfnt = _read_sfnt_metadata(path)
    if sfnt and sfnt.get('family'):
        family = _canonical_family(sfnt['family'])
        is_variable = bool(sfnt['variable'] or fn_meta['variable'])
        style = sfnt['style'] if sfnt['style'] == 'italic' else fn_meta['style']
        weight = sfnt['weight'] if sfnt['weight'] is not None else fn_meta['weight']
        w_min = sfnt['weight_min'] if is_variable else weight
        w_max = sfnt['weight_max'] if is_variable else weight
        arabic = bool(sfnt['arabic'] or family in KNOWN_ARABIC_FAMILIES)
    else:
        family = fn_meta['family']
        is_variable = fn_meta['variable']
        style = fn_meta['style']
        weight = fn_meta['weight']
        w_min = fn_meta['weight_min']
        w_max = fn_meta['weight_max']
        arabic = bool(fn_meta['arabic'] or family in KNOWN_ARABIC_FAMILIES)

    if is_variable:
        w_min = min(w_min, 100) if w_min <= 200 else w_min
        w_max = max(w_max, 900) if w_max >= 800 else w_max

    return {
        'family': family,
        'path': path,
        'weight': int(weight),
        'weight_name': _weight_label(int(weight)),
        'style': style,
        'variable': bool(is_variable),
        'weight_min': int(w_min),
        'weight_max': int(w_max),
        'arabic': arabic,
        'format': _font_format(path),
        'web_supported': path.suffix.lower() in WEB_FACE_EXTENSIONS,
    }


def _default_search_dirs(extra_dirs: Iterable[str | Path] | None = None) -> list[Path]:
    raw_dirs: list[Path] = []
    if extra_dirs:
        for d in extra_dirs:
            raw_dirs.append(Path(d).expanduser())
    env_dir = os.environ.get('SADEQ_FONT_DIR')
    if env_dir:
        raw_dirs.append(Path(env_dir).expanduser())
    raw_dirs.extend([
        FONT_DIR,
        Path.home() / 'Library/Fonts',
        Path('/Library/Fonts'),
        Path('/System/Library/Fonts'),
        Path('/System/Library/Fonts/Supplemental'),
    ])
    seen: set[str] = set()
    out: list[Path] = []
    for d in raw_dirs:
        key = str(d.resolve()) if d.exists() else str(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def clear_font_cache() -> None:
    """Clear the in-memory font discovery cache."""
    _FONT_CACHE.clear()


def _face_rank(face: dict[str, Any], dir_priority: int) -> tuple[int, int, int, int, str]:
    """Lower rank tuple is preferred when deduplicating identical (family, weight, style)."""
    name_low = face['path'].name.casefold()
    is_demo = 1 if 'demo' in name_low else 0
    not_web = 0 if face['web_supported'] else 1
    not_var = 0 if face['variable'] else 1
    has_copy_suffix = 1 if re.search(r'[-_ ]\d+\.[^.]+$', name_low) else 0
    return (not_web, dir_priority, is_demo, not_var, f'{has_copy_suffix}:{name_low}')


def discover_fonts(
    extra_dirs: Iterable[str | Path] | None = None,
    force_refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Scan local font directories (cached in memory) and index installed font families."""
    dirs = _default_search_dirs(extra_dirs)
    cache_key = tuple(str(d) for d in dirs)
    if not force_refresh and cache_key in _FONT_CACHE:
        return _FONT_CACHE[cache_key]

    families: dict[str, dict[str, Any]] = {}
    best_slot_rank: dict[tuple[str, int, str], tuple[Any, ...]] = {}

    def register_face(face: dict[str, Any], priority: int, forced_family: str | None = None) -> None:
        fam = forced_family or face['family']
        if not fam:
            return
        face = {**face, 'family': fam}
        entry = families.setdefault(fam, {
            'family': fam,
            'arabic': False,
            'variable': False,
            'weight_range': [900, 100],
            'weights': {},
            'italic_weights': {},
            'faces': [],
            'default_path': face['path'],
            'source_dir': str(face['path'].parent),
        })
        if face['arabic']:
            entry['arabic'] = True
        if face['variable']:
            entry['variable'] = True

        # Track unique (family, weight, style) slot; variable fonts use slot weight = 0
        slot_weight = 0 if face['variable'] else face['weight']
        slot_key = (fam, slot_weight, face['style'])
        rank = _face_rank(face, priority)
        prev = best_slot_rank.get(slot_key)
        if prev is not None and rank >= prev:
            return
        best_slot_rank[slot_key] = rank

        # Replace existing face in same slot if upgrading rank
        entry['faces'] = [
            f for f in entry['faces']
            if not ((0 if f['variable'] else f['weight']) == slot_weight and f['style'] == face['style'])
        ]
        entry['faces'].append(face)

        bucket = entry['italic_weights'] if face['style'] == 'italic' else entry['weights']
        if face['variable']:
            bucket['variable'] = face
            bucket.setdefault(400, face)
        else:
            bucket[face['weight']] = face

        entry['weight_range'][0] = min(entry['weight_range'][0], face['weight_min'])
        entry['weight_range'][1] = max(entry['weight_range'][1], face['weight_max'])

    # Priority 0: explicit FONTS env overrides (ensures Hacen Beirut & Alexandria stay first-class)
    for legacy_name, legacy_path in FONTS.items():
        if legacy_path.is_file():
            register_face(_inspect_font_file(legacy_path), priority=0, forced_family=legacy_name)

    for idx, directory in enumerate(dirs, start=1):
        if not directory.is_dir():
            continue
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            continue
        for item in entries:
            if not item.is_file() or item.name.startswith('.'):
                continue
            if item.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            face = _inspect_font_file(item)
            register_face(face, priority=idx)

    # Finalize default_path and sorted faces for deterministic lookups
    for fam, entry in families.items():
        entry['faces'].sort(key=lambda f: (0 if f['style'] == 'normal' else 1, 0 if f['variable'] else 1, f['weight']))
        normal_faces = [f for f in entry['faces'] if f['style'] == 'normal' and f['web_supported']] or [
            f for f in entry['faces'] if f['style'] == 'normal'
        ] or entry['faces']
        var_normal = next((f for f in normal_faces if f['variable']), None)
        if var_normal:
            entry['default_path'] = var_normal['path']
        else:
            best_reg = min(normal_faces, key=lambda f: (abs(f['weight'] - 400), f['weight']))
            entry['default_path'] = best_reg['path']
        if entry['weight_range'][0] > entry['weight_range'][1]:
            entry['weight_range'] = [400, 400]

    _FONT_CACHE[cache_key] = families
    return families


def _find_family(catalog: dict[str, dict[str, Any]], name: str) -> dict[str, Any] | None:
    if not name:
        return None
    if name in catalog:
        return catalog[name]
    canonical = _canonical_family(name)
    if canonical in catalog:
        return catalog[canonical]
    target = _norm_key(name)
    for fam, entry in catalog.items():
        if _norm_key(fam) == target:
            return entry
    return None


def resolve_font(
    name: str,
    weight: int | str | None = None,
    fallbacks: Iterable[str] | None = None,
    style: str = 'normal',
    extra_dirs: Iterable[str | Path] | None = None,
) -> dict[str, Any]:
    """Resolve a font family + optional weight/style with ordered local fallbacks."""
    target_weight = _parse_weight_value(weight) or 400
    target_style = 'italic' if str(style or 'normal').casefold() == 'italic' else 'normal'

    # Honor explicit monkeypatched FONTS overrides first when extra_dirs is not custom
    if extra_dirs is None and name in FONTS and FONTS[name].is_file():
        face = _inspect_font_file(FONTS[name])
        matched_w = target_weight if face['variable'] else face['weight']
        return {
            'requested': name,
            'family': name,
            'path': FONTS[name],
            'weight': matched_w,
            'requested_weight': target_weight,
            'style': face['style'],
            'variable': face['variable'],
            'weight_range': (face['weight_min'], face['weight_max']),
            'arabic': bool(face['arabic'] or name in KNOWN_ARABIC_FAMILIES),
            'fallback_used': False,
            'format': face['format'],
        }

    catalog = discover_fonts(extra_dirs=extra_dirs)
    candidates = [name] + [fb for fb in (fallbacks or []) if fb and fb != name]

    for idx, candidate in enumerate(candidates):
        entry = _find_family(catalog, candidate)
        if not entry:
            continue
        faces = entry['faces']
        web_faces = [f for f in faces if f['web_supported']] or faces
        style_faces = [f for f in web_faces if f['style'] == target_style] or web_faces

        var_face = next((f for f in style_faces if f['variable']), None)
        if var_face:
            clamped_w = max(var_face['weight_min'], min(var_face['weight_max'], target_weight))
            return {
                'requested': name,
                'family': entry['family'],
                'path': var_face['path'],
                'weight': clamped_w,
                'requested_weight': target_weight,
                'style': var_face['style'],
                'variable': True,
                'weight_range': (var_face['weight_min'], var_face['weight_max']),
                'arabic': entry['arabic'],
                'fallback_used': idx > 0,
                'format': var_face['format'],
            }

        best_static = min(style_faces, key=lambda f: (abs(f['weight'] - target_weight), abs(f['weight'] - 400)))
        return {
            'requested': name,
            'family': entry['family'],
            'path': best_static['path'],
            'weight': best_static['weight'],
            'requested_weight': target_weight,
            'style': best_static['style'],
            'variable': False,
            'weight_range': (best_static['weight'], best_static['weight']),
            'arabic': entry['arabic'],
            'fallback_used': idx > 0,
            'format': best_static['format'],
        }

    raise ValueError(f'الخط المختار مو موجود على الجهاز: {name}')


# Convenient alias
resolve = resolve_font


def _build_font_url(path: Path, url_prefix: str | Callable[[Path], str] | None) -> str:
    if callable(url_prefix):
        return url_prefix(path)
    if url_prefix:
        prefix = str(url_prefix).rstrip('/')
        return f'{prefix}/{urllib.parse.quote(path.name)}'
    return path.resolve().as_uri()


def css_font_faces(
    font_names: str | Iterable[str],
    url_prefix: str | Callable[[Path], str] | None = None,
    extra_dirs: Iterable[str | Path] | None = None,
) -> str:
    """Generate clean @font-face CSS rules (variable 100 900 + multi-weight static families)."""
    names = [font_names] if isinstance(font_names, str) else list(font_names or [])
    catalog = discover_fonts(extra_dirs=extra_dirs)
    rules: list[str] = []
    emitted_keys: set[tuple[str, str, str]] = set()

    for raw_name in names:
        if not raw_name:
            continue
        entry = _find_family(catalog, raw_name)
        if not entry and raw_name in FONTS and FONTS[raw_name].is_file():
            face = _inspect_font_file(FONTS[raw_name])
            entry = {'family': raw_name, 'faces': [face]}
        if not entry:
            continue

        family_css = entry['family'].replace("'", "\\'")
        usable_faces = [f for f in entry['faces'] if f['web_supported']]
        if not usable_faces:
            continue

        for face in usable_faces:
            weight_css = (
                f"{face['weight_min']} {face['weight_max']}"
                if face['variable']
                else str(face['weight'])
            )
            style_css = face['style']
            dedup_key = (family_css, weight_css, style_css)
            if dedup_key in emitted_keys:
                continue
            emitted_keys.add(dedup_key)
            url = _build_font_url(face['path'], url_prefix)
            fmt = face['format']
            rules.append(
                f"@font-face {{\n"
                f"  font-family: '{family_css}';\n"
                f"  src: url('{url}') format('{fmt}');\n"
                f"  font-weight: {weight_css};\n"
                f"  font-style: {style_css};\n"
                f"  font-display: block;\n"
                f"}}"
            )
    return '\n'.join(rules)


def list_available_fonts(
    arabic_only: bool = False,
    extra_dirs: Iterable[str | Path] | None = None,
) -> list[dict[str, Any]]:
    """Return a clean summary of installed local font families for UI/agents."""
    catalog = discover_fonts(extra_dirs=extra_dirs)
    rows: list[dict[str, Any]] = []
    for fam in sorted(catalog, key=lambda s: (0 if catalog[s]['arabic'] else 1, s.casefold())):
        entry = catalog[fam]
        if arabic_only and not entry['arabic']:
            continue
        static_weights = sorted(w for w in entry['weights'] if isinstance(w, int))
        rows.append({
            'family': entry['family'],
            'arabic': entry['arabic'],
            'variable': entry['variable'],
            'weight_range': list(entry['weight_range']),
            'weights': static_weights,
            'default_path': str(entry['default_path']),
        })
    return rows


# --- Backward-compatible legacy functions (100% preserved signatures & error behavior) ---
def settings(raw=None):
    raw = raw or {}
    font_name = raw.get('font', 'Hacen Beirut')
    style = raw.get('style', 'classic')
    if style not in ['classic', 'academy']:
        raise ValueError('الخط أو ستايل النص غير صالح')
    if font_name in FONTS:
        if not FONTS[font_name].is_file():
            raise ValueError('الخط المختار مو موجود على الجهاز')
        return {'font': font_name, 'style': style}
    # Allow dynamically discovered local fonts as well while rejecting unknown names.
    catalog = discover_fonts()
    entry = _find_family(catalog, font_name)
    if entry and Path(entry['default_path']).is_file():
        return {'font': entry['family'], 'style': style}
    raise ValueError('الخط أو ستايل النص غير صالح')


def font(p):
    chosen = settings(p.get('typography'))['font']
    if chosen in FONTS:
        return FONTS[chosen]
    return resolve_font(chosen)['path']
