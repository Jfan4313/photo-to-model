"""Read-only NAS photos and immutable selection manifests shared by web and survey."""
import hashlib
import json
import os
import re
import statistics
import tempfile
import time
from pathlib import Path

import catalog
from reconstruction.job import digest, write

ROOT = Path(os.getenv('TWIN_LIBRARY', Path(__file__).resolve().parent/'photos')).resolve()
PREFIX = '/device/library'
ID = re.compile(r'nas[0-9a-f]{20}')
JPEG = ('.jpg', '.jpeg')
# Only short-lived names and stat identifiers are cached for the thumbnail grid.
preview_index = {}


def safe_name(value):
    return (isinstance(value, str) and bool(value) and value.isprintable() and value.strip() == value
            and value[0] not in '.*' and not any(c in value for c in '/\\:'))


def photos(folder):
    return sorted((p for p in folder.iterdir()
                   if p.suffix.lower() in JPEG and safe_name(p.name)
                   and not p.is_symlink() and p.is_file()), key=lambda p:p.name)


def folders():
    """Expose opaque IDs only. Reject links at each level, including nested directories."""
    result = {}
    if not ROOT.is_dir() or ROOT.is_symlink():
        return result
    for current, dirs, _ in os.walk(ROOT, followlinks=False):
        folder = Path(current)
        dirs[:] = sorted(d for d in dirs if safe_name(d) and not (folder/d).is_symlink())
        entries = photos(folder)
        if entries:
            relative = folder.relative_to(ROOT).as_posix()
            key = hashlib.sha256(relative.encode()).hexdigest()[:24]
            result[key] = (folder, entries)
    return result


def slot_id(path):
    meta = path.stat()
    return hashlib.sha256(f'{path.name}:{meta.st_size}:{meta.st_mtime_ns}'.encode()).hexdigest()[:24]


def folder_info(key, folder, entries):
    relative = folder.relative_to(ROOT)
    return dict(id=key, name=relative.as_posix(), count=len(entries),
                project=(relative.parts[0] if relative.parts else '模型照片')[:60])


def register(root, folder, entries, data):
    from photo_upload import require, inspect_jpeg, Problem
    name, selected = data.get('project'), data.get('photos')
    require(isinstance(name, str) and name.isprintable() and 1<=len(name.strip())<=60,
            '项目名称请输入 1 至 60 个字符')
    require(isinstance(selected,list) and 8<=len(selected)<=2000
            and all(isinstance(k,str) and re.fullmatch('[a-f0-9]{24}',k) for k in selected)
            and len(set(selected))==len(selected), '请勾选 8 至 2000 张照片')
    lookup = {slot_id(p):p for p in entries}
    require(all(k in lookup for k in selected), '文件夹内容已变化，请重新选择',409)
    rows, seen, models = [],set(),set()
    for key in selected:
        path = lookup[key]
        try:
            meta = inspect_jpeg(path, decode=False)
        except Problem as exc:
            raise Problem(path.name+' · '+str(exc)) from exc
        if meta['camera']:
            models.add(meta['camera'])
        require(len(models)<=1 and (not rows or meta['dimensions']==rows[0]['dimensions']),
                path.name+' · 相机或照片宽高不同，请分批选择')
        checksum = digest(path)
        require(slot_id(path)==key, '文件在读取中发生变化，请刷新目录',409)
        require(checksum not in seen, path.name+' · 照片内容重复')
        seen.add(checksum)
        rows.append(dict(meta, name=path.name, sha256=checksum))
    require(len({(r['lat'],r['lon']) for r in rows})>=2, '定位全部相同，请检查原片')
    lat = statistics.median(r['lat'] for r in rows)
    lon = statistics.median(r['lon'] for r in rows)
    epsg = (32600 if lat > 0 else 32700)+min(60,max(1,1+int((lon+180)//6)))
    manifest = ''.join(r['sha256']+'  '+r['name']+'\n' for r in rows).encode()
    catalog._parse_manifest(manifest,len(rows))
    relative = folder.relative_to(ROOT).as_posix()
    checksum = hashlib.sha256(manifest).hexdigest()
    identity = json.dumps([relative,name.strip(),checksum],ensure_ascii=False)
    ident = 'nas'+hashlib.sha256(identity.encode()).hexdigest()[:20]
    record = dict(id=ident, project=name.strip(), count=len(rows), folder=relative,
                  dimensions=rows[0]['dimensions'], epsg=epsg, created=time.time(), manifest_sha256=checksum)
    root.mkdir(exist_ok=True)
    target = root/ident
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root,prefix='.library-') as tmp:
            stage = Path(tmp)
            write(stage/'flight.json',record)
            (stage/'flight.sha256').write_bytes(manifest)
            try:
                stage.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    return registered(root,ident)


def source_path(relative):
    path = ROOT
    if relative!='.':
        for part in relative.split('/'):
            if not safe_name(part):
                raise ValueError('无效目录')
            path = path/part
            if path.is_symlink():
                raise ValueError('目录已变更')
    return path


def registered(root,ident):
    if not ID.fullmatch(ident):
        raise ValueError('航次编号无效')
    folder = root/ident
    row = json.loads((folder/'flight.json').read_text())
    manifest = folder/'flight.sha256'
    images = source_path(row['folder'])
    ok = (row['id']==ident and images.is_dir() and not folder.is_symlink()
          and not manifest.is_symlink() and manifest.is_file()
          and digest(manifest)==row['manifest_sha256'])
    return dict(id=ident, project=row['project'], count=row['count'], flight='NAS '+ident[-8:].upper(),
                epsg=row['epsg'], timezone=None, version=None, rtc=None, imported=True, nas=True,
                buildable=ok, created=row['created'], manifest_sha256=row['manifest_sha256'],
                coverage=(row['folder']+' · '+row['dimensions']+' px · NAS 原片，尺寸待核。'
                          if ok else 'NAS 目录或清单有变动，请重新选择。'))


def list_selections(root):
    results=[]
    for path in root.glob('nas*'):
        try:
            results.append(registered(root,path.name))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return sorted(results,key=lambda row:row['created'],reverse=True)


def config(root,ident):
    row = registered(root,ident)
    if not row['buildable']:
        raise ValueError('NAS 航次不可用')
    folder = root/ident
    manifest = folder/'flight.sha256'
    catalog._parse_manifest(manifest.read_bytes(),row['count'])
    relative = json.loads((folder/'flight.json').read_text())['folder']
    return dict(images=str(source_path(relative)),hashes=str(manifest),subset=True)


def handle(h,root,route,post,data):
    from photo_upload import Problem, require, slots
    from worker_albums import thumbnail
    try:
        match = re.fullmatch(PREFIX+r'/([a-f0-9]{24})(?:/([a-f0-9]{24}))?',route)
        if not post and match and match[2]:
            cached = preview_index.get(match[1])
            if cached and cached[0]>time.monotonic():
                name = cached[2].get(match[2])
                require(name,'照片不存在，请刷新',404)
                path = source_path(cached[1])/name
                require(not path.is_symlink() and path.is_file() and slot_id(path)==match[2],
                        '照片已变化，请刷新',404)
                return thumbnail(h,path)
        listing = folders()
        if not post and route==PREFIX:
            return h.send([folder_info(key,*value) for key,value in listing.items()])
        require(match and match[1] in listing,'文件夹不存在，请刷新',404)
        folder, entries = listing[match[1]]
        if post and not match[2]:
            require(slots.acquire(blocking=False),'照片检查繁忙，请稍后重试',429)
            try:
                return h.send(register(root,folder,entries,data),201)
            finally:
                slots.release()
        if not post and not match[2]:
            items = [dict(id=slot_id(p),name=p.name,size=p.stat().st_size) for p in entries]
            if len(preview_index)>64:
                preview_index.clear()
            preview_index[match[1]] = (time.monotonic()+120, folder.relative_to(ROOT).as_posix(),
                                       {item['id']:item['name'] for item in items})
            return h.send(items)
        if not post:
            path = next((p for p in entries if slot_id(p)==match[2]),None)
            require(path,'照片已变化，请刷新',404)
            return thumbnail(h,path)
        return h.reject(404)
    except Problem as exc:
        return h.send(dict(error=str(exc)),exc.code)
    except (ValueError,OSError):
        return h.send(dict(error='NAS 照片读取失败，请刷新并核对目录'),409)
