"""Report evidence gaps instead of declaring a candidate a measured building."""
import json
import numpy as np
import cv2 as cv
from PIL import Image

def check_cache(a):
    if json.loads((a.out/'buildings.json').read_text()) != a.blocks:
        raise ValueError('Footprints changed. Rebuild with scene in a fresh directory.')
    with Image.open(a.out/'facades.jpg') as im:
        if im.size != (a.texture,a.texture):
            raise ValueError('Texture resolution changed. Rebuild with scene in a fresh directory.')

def audit(a):
    panels = json.loads((a.out/'panels.json').read_text())
    data = []
    for b in a.blocks:
        p = np.array(b['xy'])
        mask = np.zeros_like(a.mask)
        cv.fillPoly(mask,[a.pixel(p)],1)
        keep = cv.erode(mask,np.ones((3,3),'u1')) > 0
        z = a.raw[keep & np.isfinite(a.raw)]
        flags = []
        if np.any((p <= a.start+1.1) | (p >= [a.x1-1.1,a.y1-1.1])):
            flags.append('tile_edge')
        if b['support'] < max(25, .65*len(z)):
            flags.append('limited_height_support')
        if not b['fit'] and len(z) and np.ptp(np.percentile(z,[10,90])) > 2:
            flags.append('multiple_levels_possible')
        parts = [v for v in panels if v['id'].startswith(b['id']+'.')]
        if any(v['src'] is None for v in parts):
            flags.append('no_source_for_some_panels')
        if any(v['occlusion']>.45 for v in parts):
            flags.append('occluded')
        data.append(dict(id=b['id'],method=b['method'],review=flags))
    report = dict(field_verified=False, cameras=len(a.views), points_in_tile=len(a.pts),
        bounds=[a.x0,a.y0,a.x1,a.y1], texture=a.texture, panels=len(panels),
        unsourced=sum(t['src'] is None for t in panels), buildings=data)
    (a.out/'quality.json').write_text(json.dumps(report,indent=2))
