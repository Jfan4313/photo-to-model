"""Stage only the shared system libraries used by the NAS CPU worker on Debian 12."""
from pathlib import Path
import re,subprocess,shutil
base=Path(__file__).resolve().parents[2]/'.runtime'
out=base/'survey-libs'
out.mkdir(exist_ok=True)
lib=base/'survey-py311'
files=['/usr/bin/python3.11','/usr/bin/cs2cs']
for name in ['pycolmap/_core*.so','cv2/cv*.so','scipy/linalg/_fblas*.so','PIL/_imaging.*.so']:
    files.extend(map(str,lib.glob(name)))
for name in ['_ssl','_hashlib','_sqlite3','_lzma','_bz2','_ctypes','_decimal']:
    files.extend(map(str,Path('/usr/lib/python3.11/lib-dynload').glob(name+'.*.so')))
for binary in files:
    for line in subprocess.check_output(['ldd',binary],text=True).splitlines():
        match=re.match(r'\s*(\S+) => (/\S+) ',line)
        if not match:continue
        name,path=match.groups()
        if not path.startswith(('/lib/','/usr/')) or name in ('libc.so.6','libm.so.6','libdl.so.2','libpthread.so.0','librt.so.1'):continue
        if not (out/name).exists():shutil.copyfile(path,out/name)
