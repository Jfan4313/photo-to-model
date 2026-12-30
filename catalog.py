"""Read-only survey registry. Only a registered ID crosses the client boundary."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

_BASE = Path(__file__).resolve().parent
_DATA = _BASE / 'catalog'
_SHA = re.compile(r'[0-9a-f]{64}')
# Local trust boundary: reassignment or expansion requires explicit review.
# Neither the registry JSON nor a client can supply a script or mount path.
_PINS = {}
_FIELDS = set('id project flight count version epsg rtc timezone units coverage '
              'buildable field_verified coordinate_source rtc_scope manifest_sha256 reference'.split())


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _vector(v, size):
    return (isinstance(v, list) and len(v) == size
            and all(type(n) in (int, float) and math.isfinite(n) for n in v))


def _validate_reference(row):
    ref = row['reference']
    if ref is None:
        _require(row['rtc'] is None and row['version'] is None, '无参考场景时须留空版本和原点')
        return
    _require(isinstance(ref, dict) and _vector(row['rtc'], 3)
             and _vector(ref.get('origin'), 3), '参考原点无效')
    bounds = ref.get('bounds')
    _require(_vector(bounds, 4) and bounds[0] < bounds[2] and bounds[1] < bounds[3],
             '参考范围无效')
    axes = ref.get('axes')
    _require(isinstance(axes, list) and len(axes) == 3 and all(_vector(a, 3) for a in axes)
             and axes[2] == [0, 0, 1], '场地轴无效')
    for i, a in enumerate(axes):
        for j, b in enumerate(axes):
            dot = sum(x*y for x, y in zip(a, b))
            _require(abs(dot - int(i == j)) < 1e-7, '场地轴未正交归一')
    scenes = ref.get('scenes')
    _require(isinstance(scenes, dict) and scenes and
             all(isinstance(s, str) and _SHA.fullmatch(s) for s in scenes.values()),
             '参考场景摘要无效')


def _registry():
    rows = json.loads((_DATA / 'flights.json').read_text(encoding='utf-8'))
    _require(isinstance(rows, list), '航次目录格式无效')
    ids, mounts, hashes, scenes = set(), set(), set(), set()
    for row in rows:
        _require(isinstance(row, dict) and set(row) == _FIELDS, '航次登记字段无效')
        for key in ('id', 'flight', 'project', 'timezone', 'coverage', 'coordinate_source',
                    'rtc_scope', 'manifest_sha256'):
            _require(isinstance(row[key], str) and row[key].strip(), '航次登记缺少有效文本')
        ident, flight, digest = row['id'], row['flight'], row['manifest_sha256']
        _require(re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', ident)
                 and re.fullmatch(r'[0-9]{3}', flight) and _SHA.fullmatch(digest), '航次标识或摘要无效')
        _require(ident not in ids and flight not in mounts and digest not in hashes, '重复登记航次或原片清单')
        ids.add(ident)
        mounts.add(flight)
        hashes.add(digest)
        _require(type(row['count']) is int and row['count'] >= 8
                 and type(row['epsg']) is int and row['epsg'] > 0 and row['units'] == 'm'
                 and type(row['buildable']) is bool and type(row['field_verified']) is bool
                 and (row['version'] is None or isinstance(row['version'], str) and row['version'].strip()),
                 '航次类型、单位或数量无效')
        _require(_PINS.get(ident) == (flight, row['count'], digest), '航次未批准或与授权清单不匹配')
        _validate_reference(row)
        if row['reference']:
            models = row['reference']['scenes'].values()
            _require(scenes.isdisjoint(models), '其他航次已绑定相同参考场景')
            scenes.update(models)
    return rows


def _flight(ident):
    if type(ident) is str:
        for row in _registry():
            if row['id'] == ident:
                return row
    raise ValueError('未登记的航次')


def _parse_manifest(raw, count):
    rows = {}
    seen = set()
    for line in raw.decode('utf-8').splitlines():
        parts = line.split(None, 1)
        _require(len(parts) == 2 and _SHA.fullmatch(parts[0]), '原片清单格式无效')
        digest, name = parts
        # One actual basename per row, compatible with job.py split(None, 1).
        _require(name.isprintable() and name[0] not in '.*'
                 and not any(c in name for c in '/\\:')
                 and name.lower().endswith(('.jpg', '.jpeg')), '原片名称无效')
        _require(name.casefold() not in seen, '原片名称重复')
        seen.add(name.casefold())
        rows[name] = digest
    _require(len(rows) == count, '原片数量与登记不符')
    return rows


def _manifest(row):
    if row['id'] == 'lt074':
        # Console/source tree and survey container mount the same immutable list differently.
        path = Path('/inputs/flight.sha256')
        if not path.exists():
            path = _BASE / 'compute' / 'flight.sha256'
    else:
        path = _DATA / (row['id'] + '.sha256')
    _require(not path.is_symlink() and path.is_file(), '缺少只读航次清单')
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == row['manifest_sha256'], '原片清单摘要不符')
    return _parse_manifest(raw, row['count'])


def _inputs(row):
    if row['id'] == 'lt074':
        return dict(images='/flight', hashes='/inputs/flight.sha256',
                    scene='/inputs/scene.json', marks='/inputs/marks.json',
                    adapter='/inputs/site_model.py')
    # New registrations default to a restricted set, without any site control or model.
    return dict(images='/flight' + row['flight'],
                hashes='/app/catalog/' + row['id'] + '.sha256', subset=True)


def list_flights() -> list[dict]:
    """Fresh reference metadata. Only check the small manifests here, never scan photos."""
    rows = _registry()
    for row in rows:
        try:
            _manifest(row)
        except (ValueError, OSError):
            row['buildable'] = False
            row['input_warning'] = '原片清单缺失、不可读或与登记不符'
    return rows


def worker_config(ident) -> dict:
    """Server-side inputs only. Never merge this dict with a previous job or client data."""
    row = _flight(ident)
    _require(row['buildable'], '该航次未开放计算')
    _manifest(row)
    return _inputs(row)


def _verify_files(root, rows, subset):
    if not subset:
        actual = {p.name for p in root.iterdir() if p.suffix.lower() in ('.jpg', '.jpeg')}
        _require(actual == set(rows), '整航次原片集合发生变化')
    for name, expected in rows.items():
        path = root / name
        _require(not path.is_symlink() and path.is_file(), '原片缺失或指向链接')
        digest = hashlib.sha256()
        with path.open('rb') as fp:
            for chunk in iter(lambda: fp.read(1024 * 1024), b''):
                digest.update(chunk)
        _require(digest.hexdigest() == expected, '原片摘要不符')
    return len(rows)


def verify_originals(ident) -> int:
    """Explicit offline audit of worker mounts. No jobs, writes or image decoding."""
    row = _flight(ident)
    cfg = _inputs(row)
    return _verify_files(Path(cfg['images']), _manifest(row), cfg.get('subset', False))


def reference_coverage(ident, scene_sha256, east, north) -> str:
    """Check an absolute projected point against a specific historical tile, never visibility."""
    row = _flight(ident)
    ref = row['reference']
    if not ref or scene_sha256 not in ref['scenes'].values() or not _vector([east, north], 2):
        return 'unknown'
    de = east - row['rtc'][0] - ref['origin'][0]
    dn = north - row['rtc'][1] - ref['origin'][1]
    x, y = (a[0]*de + a[1]*dn for a in ref['axes'][:2])
    x0, y0, x1, y1 = ref['bounds']
    return 'inside_extent' if x0 <= x <= x1 and y0 <= y <= y1 else 'outside_extent'

# The writable upload registry is separate from reviewed flights. No paths, scripts
# or reference geometry are accepted from an upload record.
UPLOAD_ID = re.compile(r'up[0-9a-f]{20}')


def imported_flight(root, ident):
    if not isinstance(ident, str) or not UPLOAD_ID.fullmatch(ident):
        raise ValueError('未登记的导入航次')
    folder = root / ident
    path = folder / 'flight.json'
    _require(not folder.is_symlink() and not path.is_symlink(), '航次目录异常')
    row = json.loads(path.read_text(encoding='utf8'))
    _require(row['id'] == ident and type(row['count']) is int and 8 <= row['count'] <= 2000
             and isinstance(row['project'], str) and type(row['epsg']) is int
             and _SHA.fullmatch(row['manifest_sha256']), '航次登记无效')
    image_dir = folder / 'images'
    manifest = folder / 'flight.sha256'
    ok = (image_dir.is_dir() and not image_dir.is_symlink() and manifest.is_file()
          and not manifest.is_symlink()
          and hashlib.sha256(manifest.read_bytes()).hexdigest() == row['manifest_sha256'])
    return dict(id=ident, flight='导入 '+ident[-8:].upper(), project=row['project'],
                count=row['count'], epsg=row['epsg'], imported=True, version=None,
                timezone=None, rtc=None, units='m', field_verified=False,
                created=row['created'], buildable=ok, manifest_sha256=row['manifest_sha256'],
                coverage=(row['dimensions']+' px · 已校验原片定位与高度，重叠度和尺寸待核。'
                          if ok else '原片目录或清单异常，暂不可建模。'))


def list_imports(root):
    rows = []
    for folder in root.glob('up*'):
        try:
            rows.append(imported_flight(root, folder.name))
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return sorted(rows, key=lambda item:item['created'], reverse=True)


def import_config(root, ident):
    row = imported_flight(root, ident)
    _require(row['buildable'], '导入清单校验失败')
    folder = root / ident
    manifest = folder / 'flight.sha256'
    _parse_manifest(manifest.read_bytes(), row['count'])
    return dict(images=str(folder / 'images'), hashes=str(manifest))
