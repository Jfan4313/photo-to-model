"""Reproject calibrated photos into an existing UV layout without changing mesh buffers."""
import json
import cv2 as cv
import numpy as np

def repaint(s):
    a = s.a
    recipe = json.loads((a.base / a.cfg['anchor_textures']).read_text())
    size = a.texture
    base = recipe['size']
    if size == base:
        return
    im = s.j['images'][recipe.get('image_index', 0)]
    view = s.j['bufferViews'][im['bufferView']]
    prev = cv.imdecode(np.frombuffer(s.data, np.uint8, view['byteLength'], view.get('byteOffset', 0)), 1)
    if prev.shape[:2] != (base, base):
        raise ValueError('UV recipe and input dimensions differ')
    canvas = cv.resize(prev, (size, size), interpolation=cv.INTER_LINEAR)
    scale = size / base
    lookup = {v.name:i for i,v in enumerate(a.views)}
    records = []
    for tile in sorted(recipe['tiles'],key=lambda t:t['image']):
        cam = lookup[tile['image']]
        x,y,w,h = tile['rect']
        i,j = round(x*scale),round(y*scale)
        width,height = round((x+w)*scale)-i,round((y+h)*scale)-j
        target = canvas[j:j+height,i:i+width]
        if 'crop' in tile:
            left,top,r,b = tile['crop']
            src = a.photo(cam,1)[top:top+b,left:left+r]
            target[:] = cv.resize(src,(width,height),interpolation=cv.INTER_LANCZOS4)
        else:
            grid = np.array(tile['grid'],'f4')
            for start in range(0,height,80):
                block = target[start:start+80]
                u,v = np.meshgrid((np.arange(width)+.5)/width,(start+np.arange(len(block))+.5)/height)
                # Interpolate geometrically at full floating-point precision to avoid texel banding.
                u *= grid.shape[1]-1
                v *= grid.shape[0]-1
                l,m = u.astype(int),v.astype(int)
                du,dv = (u-l)[...,None],(v-m)[...,None]
                xyz = (grid[m,l]*(1-du)+grid[m,l+1]*du)*(1-dv)+(grid[m+1,l]*(1-du)+grid[m+1,l+1]*du)*dv
                block[:] = a.sample(cam,xyz,1)
        records.append(dict(source=tile['image'],rect=[i,j,width,height],mode='native-crop' if 'crop' in tile else 'projected'))
    ok, encoded = cv.imencode('.jpg',canvas,[cv.IMWRITE_JPEG_QUALITY,96,cv.IMWRITE_JPEG_SAMPLING_FACTOR,cv.IMWRITE_JPEG_SAMPLING_FACTOR_444])
    if not ok:
        raise IOError('Subject encoding failed')
    im.update(bufferView=s.buffer(encoded.tobytes()),mimeType='image/jpeg')
    s.subject.update(texture=size,patches=records)
