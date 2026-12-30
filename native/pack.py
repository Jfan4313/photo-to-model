"""Create the checked app-local Python distribution and CUDA sidecar."""
import zipfile,hashlib,sys,shutil,json
from pathlib import Path
repo=Path(__file__).resolve().parent
deps=Path(sys.argv[1]);target=Path(sys.argv[2])
def sha(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
cuda=deps/'cuda.zip'
assert sha(cuda)=='e9c5cbd84c2ea986d2e970a2473fc2d2e6b34a2cdcf5d3df2765c319a63af881'
assert hashlib.md5((deps/'python.zip').read_bytes()).hexdigest()=='6d9aa08531d48fcc261ba667e2df17c4'
libs=list(sorted((deps/'wheels').glob('*.whl')))
assert len(libs)==9
name=target/'native-new.zip'
with zipfile.ZipFile(name,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as out:
 for f in [deps/'python.zip',*libs]:
  with zipfile.ZipFile(f) as z:
   for n in z.namelist():
    if n.endswith('/') or n=='python311._pth':continue
    data=z.read(n)
    if n.startswith('pycolmap.libs/') and n.startswith(('pycolmap.libs/msvcp140-','pycolmap.libs/vcomp140-','pycolmap.libs/msvcp140_2-')):
     out.writestr(n.split('/')[1].split('-')[0]+'.dll',data)
    out.writestr(n,data)
 out.writestr('python311._pth','python311.zip\n.\nimport site\n')
 for f in ['sfm.py','dense.py','mesh.py','maps.py','gaussians.py','repair.py','run.py']:
  out.write(repo/f,f)
 if (deps/'vc').exists():
  for f in sorted((deps/'vc').glob('*')):
   if f.suffix!='.dll':
    out.write(f,'licenses/vc/'+f.name)
    continue
   if f.name not in out.namelist():out.write(f,f.name)
if not (target/'cuda.zip').exists():shutil.copyfile(cuda,target/'cuda.zip')
assert sha(target/'cuda.zip')==sha(cuda)
name.replace(target/'native.zip')
name=target/'native.zip'
d={f.name:sha(f) for f in libs+[deps/'python.zip',cuda,name]}
if (deps/'vc/source.json').exists():d['vc']=json.loads((deps/'vc/source.json').read_text())
(repo/'checksums.json').write_text(json.dumps(d,indent=2))
(repo.parent/'compute'/'nativehash.go').write_text('package main\n\nconst nativePack = "'+d[name.name]+'"\nconst cudaPack = "'+d['cuda.zip']+'"\n')
print(name,name.stat().st_size,d[name.name])
