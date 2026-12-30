"""Fixed-name, private output sets. Only expose completed jobs."""
import hashlib,os,struct,json,re
from pathlib import Path
from runs import RUNTIME as runtime
names=set('10.glb 25.glb 50.glb 75.glb cloud.bin contours.geojson dense.ply dom.jpg dom.tif dsm.bin dsm.png dsm.tif dtm.bin dtm.png dtm.tif filled.glb filled.tif gaussian.ply lines.json mask.tif repair.jpg scene.splat report.json'.split())
def check_mesh(path):
    with path.open('rb') as f:
        magic,v,total,n,kind=struct.unpack('<4sIII4s',f.read(20))
        if (magic,v,total,kind)!=(b'glTF',2,path.stat().st_size,b'JSON') or not 0<n<=4194304:raise ValueError('header')
        gl=json.loads(f.read(n))
        if not gl.get('meshes') or any('uri' in a for k in ['buffers','images'] for a in gl.get(k,[])):raise ValueError('dependency')
        bl,bt=struct.unpack('<I4s',f.read(8))
        if bt!=b'BIN\0' or bl+n+28!=total:raise ValueError('payload')
def accept(h,j,name,size):
    if name not in names or not 0<size<=256*1024**2:return h.reject(400)
    if name.endswith('json') and size>4*1024**2:return h.reject(400)
    folder=runtime/j['id'];folder.mkdir(exist_ok=True)
    tmp=folder/(name+'.part')
    sha=hashlib.sha256()
    with tmp.open('xb') as f:
        try:
            left=size
            while left:
                b=h.rfile.read(min(left,256*1024))
                if not b:raise ValueError('truncated')
                sha.update(b);f.write(b);left-=len(b)
            f.flush()
            if sha.hexdigest()!=h.headers.get('X-SHA256'):raise ValueError('digest')
            if name.endswith('.glb'):check_mesh(tmp)
            if name.endswith('json'):json.loads(tmp.read_bytes())
            os.replace(tmp,folder/name)
        finally:tmp.unlink(missing_ok=True)
    return h.send({'ok':True})
def validate(folder,mode):
    if any(not (folder/k).is_file() for k in names-{'filled.glb'}):raise ValueError('incomplete')
    report=json.loads((folder/'report.json').read_bytes())
    if report['images']!=(61 if mode=='full' else 16) or report['geo']['grid']!=816:raise ValueError('mismatched flight')
    if report['repair']['count'] and not (folder/'filled.glb').is_file():raise ValueError('missing repair')
    for k,n in [('cloud.bin',15),('scene.splat',32)]:
        if (folder/k).stat().st_size!=n*report['gaussian']['count']:raise ValueError('splat count')
    for k in ['dsm.bin','dtm.bin']:
        if (folder/k).stat().st_size!=816**2*4:raise ValueError('grid size')
def read(h,p,binary):
    match=re.fullmatch('/device/products/([a-f0-9]{24})/([a-z0-9.]+)',p)
    if not match:return h.reject(404)
    ident,name=match.groups()
    if name not in names or not (runtime/(ident+'.json')).is_file():return h.reject(404)
    return binary(h,runtime/ident/name,'application/octet-stream')
