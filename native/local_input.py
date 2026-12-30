"""Read GPS from the selected originals and project to a per-flight UTM zone."""
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image


def project(latitude, longitude, zone, south):
    # WGS84 transverse Mercator series through sixth order.
    a = 6378137.0
    e = 1 - (1 - 1 / 298.257223563)**2
    phi = math.radians(latitude)
    delta = math.radians(longitude - (zone * 6 - 183))
    delta = (delta + math.pi) % (2 * math.pi) - math.pi
    s, c = math.sin(phi), math.cos(phi)
    n = a / math.sqrt(1 - e*s*s)
    t = math.tan(phi)**2
    v = e*c*c/(1-e)
    x = c * delta
    m = a * ((1-e/4-3*e**2/64-5*e**3/256)*phi
             -(3*e/8+3*e**2/32+45*e**3/1024)*math.sin(2*phi)
             +(15*e**2/256+45*e**3/1024)*math.sin(4*phi)
             -35*e**3/3072*math.sin(6*phi))
    east = 500000 + .9996*n*(x + (1-t+v)*x**3/6 + (5-18*t+t*t+72*v-58*e/(1-e))*x**5/120)
    north = .9996*(m+n*math.tan(phi)*(x*x/2+(5-t+9*v+4*v*v)*x**4/24
                 +(61-58*t+t*t+600*v-330*e/(1-e))*x**6/720))
    return east, north + (10000000 if south else 0)


def read_image(path):
    try:
        with Image.open(path, formats=['JPEG']) as im:
            if im.width * im.height > 85_000_000:
                raise ValueError('像素过大')
            exif = im.getexif()
            tags = exif.get_ifd(34853)
            if not all(k in tags for k in (1, 2, 3, 4, 6)):
                raise ValueError('缺少 GPS 经纬度或高度')
            def coordinate(key, pos, neg, limit):
                direction = tags[key-1]
                d, m, s = map(float, tags[key])
                value = d + m/60 + s/3600
                if direction not in (pos, neg) or not (0 <= d and 0 <= m < 60 and 0 <= s < 60 and value <= limit):
                    raise ValueError('经纬度无效')
                return -value if direction == neg else value
            lat = coordinate(2, 'N', 'S', 84)
            lon = coordinate(4, 'E', 'W', 180)
            z = float(tags[6]) * (-1 if tags.get(5) in (1,b'\x01') else 1)
            if lat < -80 or not math.isfinite(z) or not (lat or lon):
                raise ValueError('定位或高度无效')
            im.draft('RGB', (max(1,im.width//8),max(1,im.height//8)))
            im.load()
            return lat, lon, z, str(exif.get(272, '')).strip()
    except Exception as exc:
        raise ValueError(str(exc) if isinstance(exc, ValueError) else 'JPEG 或定位数据不可读') from exc


def inventory(images):
    files = sorted(images.glob('*.JPG'))
    if not 8 <= len(files) <= 2000:
        raise ValueError('需要 8 至 2000 张照片')
    labels = json.loads(Path('selection.json').read_text(encoding='utf8'))
    rows, models = [], set()
    for index, file in enumerate(files):
        try:
            with Image.open(file, formats=['JPEG']) as im:
                size = im.size
            if index and size != dimensions:
                raise ValueError('宽高与首张不一致')
            dimensions = size
            lat, lon, height, model = read_image(file)
            if model:
                models.add(model)
            if len(models) > 1:
                raise ValueError('相机型号不一致')
            rows.append((lat,lon,height))
        except Exception as exc:
            raise ValueError(labels[index]+' · '+str(exc)) from exc
    lat, lon, _ = np.median(rows, axis=0)
    zone = min(60,max(1,1+int((lon+180)//6)))
    epsg = (32700 if lat < 0 else 32600) + zone
    points = np.array([(*project(a,b,zone,lat<0),z) for a,b,z in rows])
    if np.ptp(points[:,:2],axis=0).max() < 0.1:
        raise ValueError('照片定位过于集中，无法计算尺度')
    if np.ptp(points[:,:2],axis=0).max() > 30000:
        raise ValueError('航片分布过远，请按场地分批选择')
    rtc = np.rint(np.median(points,axis=0))
    return dict(gps=dict(zip([p.name for p in files],points.tolist())),rtc=rtc.tolist(),
                epsg=epsg,dimensions=list(dimensions))
