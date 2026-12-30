"""Offline engine. Configure only through CLI arguments and data files."""
import argparse,time,sys,os
from bundle import *
import flight,stereo,surfaces,landscape,quality
def run(path,dest,pack=False,texture=None):
 a=Survey(path,dest)
 a.texture=texture or a.cfg.get('texture',4096)
 if a.texture not in (2048,4096,8192):raise ValueError('Unsupported texture resolution')
 print(len(a.views),'cameras',len(a.pts),'points in tile',len(a.blocks),'volumes',flush=True)
 if not pack:surfaces.process(a)
 else:quality.check_cache(a)
 quality.audit(a)
 s=Scene(a);foundation(a,s);landscape.detail(s)
 s.export()
def main():
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('mode',choices=['photos','scene','pack'])
 ap.add_argument('input',type=Path)
 ap.add_argument('output',type=Path)
 ap.add_argument('--level',type=int,default=1,choices=range(5));ap.add_argument('--threads',type=int,default=4)
 ap.add_argument('--texture',type=int,choices=[2048,4096,8192],help='Texture atlas edge, independent from stereo level')
 ap.add_argument('--limit',type=int,default=0,help='Optional nearest-to-center test subset')
 args=ap.parse_args()
 source=args.input.resolve();dest=args.output.resolve();start=time.monotonic()
 if args.mode!='pack':dest.mkdir(parents=True,exist_ok=False)
 if args.mode=='photos':
  os.chdir(dest)
  flight.calibrate(source,args.limit,args.level,args.threads)
  stereo.run(args.level,args.threads)
  inv=json.loads(Path('inventory.json').read_text())
  source=dest/'scene.json'
  source.write_text(json.dumps(dict(images='images',metric='metric',points='points.ply',rtc=inv['rtc'],epsg=inv['epsg']),indent=1))
 run(source,dest,args.mode=='pack',args.texture)
 print('elapsed',round(time.monotonic()-start,2),'s')
if __name__=='__main__':main()
