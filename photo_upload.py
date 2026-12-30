"""Private browser uploads. Only sealed, verified flights enter the NAS registry."""
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import statistics
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

from PIL import Image

import catalog
from reconstruction.job import write

PREFIX = '/device/imports'
ROUTE = re.compile(PREFIX + r'/(up[0-9a-f]{20})/(finish|discard|photos/[0-9]{1,4})')
MAX_FILE = 64 * 1024**2
RESERVE = 4 * 1024**3
EXPIRY = 24 * 3600
# Bound memory while decoding and avoid concurrent writes to the same draft.
slots = threading.BoundedSemaphore(2)
guard = threading.Lock()
active = set()


class Problem(Exception):
    def __init__(self, message, code=422):
        super().__init__(message)
        self.code = code


def require(value, message, code=422):
    if not value:
        raise Problem(message, code)


def space(root, extra=0):
    require(shutil.disk_usage(root).free >= RESERVE + extra, 'NAS 剩余空间不足，请先释放空间', 507)


def inspect_jpeg(path, decode=True):
    try:
        with Image.open(path, formats=['JPEG']) as im:
            width, height = im.size
            require(width * height <= 85_000_000, '照片像素过大')
            exif = im.getexif()
            gps = exif.get_ifd(34853)
            require(all(k in gps for k in (1, 2, 3, 4, 6)), '缺少 GPS 经纬度或高度，请用带定位的原片')
            def decimal(k, pos, neg, limit):
                sign = gps[k-1]
                d, m, s = map(float, gps[k])
                val = d + m/60 + s/3600
                require(sign in (pos, neg) and d >= 0 and 0 <= m < 60 and 0 <= s < 60
                        and val <= limit, '经纬度无效')
                return -val if sign == neg else val
            lat = decimal(2, 'N', 'S', 90)
            lon = decimal(4, 'E', 'W', 180)
            require(-80 <= lat <= 84 and (lat or lon) and math.isfinite(float(gps[6])),
                    '定位或高度无效，请检查原片')
            camera = str(exif.get(272, '')).strip()[:100]
            # Check the entire JPEG stream at reduced resolution, never resave the original.
            im.draft('RGB', (max(1, width//8), max(1, height//8)))
            if decode:
                im.load()
        return dict(dimensions=f'{width} × {height}', camera=camera, lat=lat, lon=lon)
    except Problem:
        raise
    except Exception as exc:
        raise Problem('JPEG 损坏或定位数据不可读') from exc


def start(root, owner, data):
    name = data.get('project')
    count = data.get('count')
    require(isinstance(name, str) and 1 <= len(name.strip()) <= 60 and name.isprintable(),
            '项目名称请输入 1 至 60 个可见字符')
    require(type(count) is int and 8 <= count <= 2000, '每批请选择 8 至 2000 张照片')
    root.mkdir(exist_ok=True)
    space(root)
    with guard:
        for folder in root.glob('.pending-up*'):
            key = folder.name[9:]
            if (catalog.UPLOAD_ID.fullmatch(key) and not folder.is_symlink()
                    and key not in active and time.time()-folder.stat().st_mtime > EXPIRY):
                shutil.rmtree(folder)
        ident = 'up'+secrets.token_hex(10)
        folder = root / ('.pending-'+ident)
        folder.mkdir(mode=0o700)
        (folder/'images').mkdir()
        write(folder/'draft.json', dict(owner=owner, id=ident, project=name.strip(), count=count, files={}))
    return {'id':ident}


@contextmanager
def exclusive(ident):
    with guard:
        require(ident not in active, '上一张仍在处理，请稍后重试', 409)
        active.add(ident)
    try:
        yield
    finally:
        with guard:
            active.remove(ident)


def receive(folder, draft, slot, filename, size, stream):
    require(0 <= slot < draft['count'], '照片序号无效', 400)
    require(isinstance(filename,str) and 0 < len(filename) <= 255 and filename.isprintable()
            and not any(c in filename for c in '/\\:')
            and filename.lower().endswith(('.jpg','.jpeg')), '仅接受 JPG 或 JPEG 原片')
    require(0 < size <= MAX_FILE, '单张照片应大于 0 且不超过 64 MiB', 413)
    space(folder, size)
    files = draft['files']
    ident = str(slot)
    filename_out = f'photo{slot:05d}.jpg'
    sha = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with path.open('wb') as f:
            remaining = size
            while remaining:
                chunk = stream.read(min(remaining, 256*1024))
                require(chunk, '传输中断，请重试', 400)
                f.write(chunk)
                sha.update(chunk)
                remaining -= len(chunk)
            f.flush()
            os.fsync(f.fileno())
        checksum = sha.hexdigest()
        if ident in files:
            require(files[ident]['sha256']==checksum, '该照片序号已使用', 409)
            return {'received':len(files)}
        for previous in files.values():
            require(previous['sha256'] != checksum, '内容重复，已选 '+previous['original'])
        row = inspect_jpeg(path)
        if files:
            first = next(iter(files.values()))
            require(first['dimensions']==row['dimensions'], '照片宽高与首张不一致，建议分批导入')
            require(not row['camera'] or all(not x['camera'] or x['camera']==row['camera']
                    for x in files.values()), '相机型号不同，请分批导入')
        row.update(original=filename, filename=filename_out, sha256=checksum, size=size)
        path.replace(folder/'images'/filename_out)
        files[ident] = row
        write(folder/'draft.json', draft)
        return {'received':len(files)}
    finally:
        path.unlink(missing_ok=True)


def finish(root, folder, draft, count):
    rows = [draft['files'][k] for k in sorted(draft['files'], key=int)]
    require(type(count) is int and count == len(rows) and count >= 8, '已核验的张数不符或不足 8 张')
    require(len({(r['lat'],r['lon']) for r in rows}) >= 2, '照片定位全部相同，无法确定航测尺度')
    lat = statistics.median(r['lat'] for r in rows)
    lon = statistics.median(r['lon'] for r in rows)
    epsg = (32600 if lat > 0 else 32700)+min(60,max(1,1+int((lon+180)//6)))
    require({p.name for p in (folder/'images').iterdir()} == {r['filename'] for r in rows},
            '照片列表发生变化，请重试')
    manifest = ''.join(r['sha256']+'  '+r['filename']+'\n' for r in rows).encode()
    (folder/'flight.sha256').write_bytes(manifest)
    ident = draft['id']
    write(folder/'flight.json', dict(id=ident, project=draft['project'], count=count,
          dimensions=rows[0]['dimensions'], created=time.time(), epsg=epsg,
          manifest_sha256=hashlib.sha256(manifest).hexdigest()))
    # One same-filesystem rename publishes the complete batch. No queue operation here.
    folder.rename(root/ident)
    return catalog.imported_flight(root, ident)


def handle(h, root, route, session, data):
    owner = hashlib.sha256(session.encode()).hexdigest()
    try:
        if route == PREFIX:
            return h.send(start(root, owner, data), 201)
        match = ROUTE.fullmatch(route)
        require(match, '无效的导入操作', 404)
        ident, op = match.groups()
        with exclusive(ident):
            folder = root/('.pending-'+ident)
            done = (root/ident/'flight.json').is_file()
            if done:
                require(op=='finish', '已完成的航次不可覆盖', 409)
                folder = root/ident
            require((folder/'draft.json').is_file(), '导入已过期，请重新选择照片', 404)
            draft = json.loads((folder/'draft.json').read_text())
            require(draft['owner']==owner and draft['id']==ident, '该批照片属于其他浏览器', 403)
            if done:
                return h.send(catalog.imported_flight(root, ident))
            if op=='discard':
                shutil.rmtree(folder)
                return h.send({'ok':True})
            if op=='finish':
                return h.send(finish(root, folder, draft, data.get('count')))
            require(slots.acquire(blocking=False), '上传繁忙，请稍后重试', 429)
            try:
                name = unquote(h.headers.get('X-Photo-Name',''), errors='strict')
                h.connection.settimeout(120)
                result = receive(folder, draft, int(op.split('/')[-1]), name,
                                 int(h.headers.get('Content-Length','0')), h.rfile)
                return h.send(result)
            finally:
                slots.release()
    except Problem as e:
        return h.send({'error':str(e)},e.code)
