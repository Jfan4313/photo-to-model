#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p engine
cp ../native/sfm.py ../native/dense.py ../native/mesh.py ../native/local_input.py ../native/local_run.py engine/
python3 - <<'PYBUILD'
from pathlib import Path
html=Path('../public/environment.html').read_text()
html=html.replace('周边场景','本机模型').replace('建模精度','本机选图').replace('周边含推定几何，未做现场量测校准','尺寸待现场复核')
html=html.replace('/environment.bundle.js','/preview.js')
html=html.replace('<a href="/">‹ 工作台</a><a href="/#precision">本机选图</a>', '<a href="/">‹ 本机选图</a>')
html=html.replace('href="/environment">返回站点场景','href="/">返回本机选图')
Path('local/preview.html').write_text(html)
PYBUILD
esbuild ../environment.js --bundle --define:import.meta.url=location.href --define:LOCAL_PREVIEW=true --minify --outfile=local/preview.js
export CGO_ENABLED=0
GOOS=windows GOARCH=amd64 go build -buildvcs=false -trimpath -ldflags='-s -w' -o PhotoModel-Worker.exe .
sha256sum PhotoModel-Worker.exe
