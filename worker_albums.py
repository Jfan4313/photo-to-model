"""Read-only flight access for the paired Windows worker."""
from io import BytesIO
from PIL import Image
import json
import re
from pathlib import Path

import catalog
import runs


def album(ident, row, base):
    if row.get('nas'):
        cfg = runs.nas_library.config(runs.IMPORTS,ident)
        images = Path(cfg['images'])
        rows = catalog._parse_manifest(Path(cfg['hashes']).read_bytes(),row['count'])
        names = list(rows)
    elif row.get('imported'):
        cfg = catalog.import_config(runs.IMPORTS, ident)
        images = Path(cfg['images'])
        manifest = Path(cfg['hashes'])
        rows = catalog._parse_manifest(manifest.read_bytes(), row['count'])
        names = [item['original'] for item in sorted(
            json.loads((images.parent/'draft.json').read_text())['files'].values(),
            key=lambda item:item['filename'])]
    else:
        rows = catalog._manifest(row)
        images = (base/'data/demo/images' if ident=='lt074' else Path('/flight075'))
        names = list(rows)
    photos = [dict(name=name, sha256=sha) for name,sha in zip(names,rows.values(),strict=True)]
    return images, list(rows), photos


def serve(h, route, base, binary):
    flights = runs.flights()
    if route=='/worker/albums':
        return h.send([dict(id=f['id'],project=f['project'],flight=f['flight'],count=f['count'])
                       for f in flights.values() if f['buildable']])
    match = re.fullmatch(r'/worker/albums/([a-z0-9_-]+)(?:/([0-9]{1,4})(/thumb)?)?',route)
    if not match or match[1] not in flights or not flights[match[1]]['buildable']:
        return h.reject(404)
    images, names, photos = album(match[1], flights[match[1]], base)
    if match[2] is None:
        return h.send(photos)
    slot = int(match[2])
    if slot>=len(names):
        return h.reject(404)
    path = images/names[slot]
    if path.is_symlink() or not path.is_file():
        return h.reject(404)
    if match[3]:
        return thumbnail(h,path)
    return binary(h,path,'image/jpeg')


def thumbnail(h,path):
    with Image.open(path,formats=['JPEG']) as image:
        image.draft('RGB',(240,160))
        image.thumbnail((240,160))
        buffer=BytesIO()
        image.convert('RGB').save(buffer,'JPEG',quality=78)
    return h.send(buffer.getvalue(),typ='image/jpeg')
