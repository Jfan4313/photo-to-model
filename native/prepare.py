"""Read GNSS coordinates from EXIF inventory."""
import json,subprocess,sys
from pathlib import Path
d=json.loads(Path(sys.argv[1]).read_text())
geo=''.join(f"{x['latitude']} {x['longitude']} {x['altitude']}\n" for x in d)
result=subprocess.check_output(['cs2cs','EPSG:4326','EPSG:32649','-f','%.6f'],input=geo.encode()).decode()
positions={x['filename']:list(map(float,p.split())) for x,p in zip(d,result.splitlines())}
assert len(positions)==61 and all(abs(x-574096)<300 and abs(y-2536870)<300 for x,y,z in positions.values())
Path(__file__).with_name('exif.json').write_text(json.dumps(positions,sort_keys=True,indent=1))
Path(__file__).with_name('wgs.json').write_text(json.dumps([[*positions[x['filename']][:2],x['longitude'],x['latitude']] for x in d]))
