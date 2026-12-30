"""Temporary JPEG fixtures only. Never call a reconstruction command."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch,Mock
from urllib.parse import quote
from PIL import Image,TiffImagePlugin
import catalog,runs,photo_upload as uploads
from reconstruction import job


def photo(index, gps=True, model='Fixture', dimensions=(320,240)):
    buffer=BytesIO()
    exif=Image.Exif()
    exif[272]=model
    q=TiffImagePlugin.IFDRational
    if gps:
        exif[34853]={1:'N',2:(q(22),q(55),q(39)),3:'E',4:(q(112),q(20),q(10+index,10)),6:q(123)}
    Image.new('RGB',dimensions,(50+index*5,125,130)).save(buffer,format='JPEG',exif=exif)
    return buffer.getvalue()


class Upload(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.imports=self.root/'imports'
        self.enterContext(patch.object(runs,'IMPORTS',self.imports))
        self.disk=self.enterContext(patch.object(uploads.shutil,'disk_usage'))
        self.disk.return_value.free=10**11
        self.sid='test-session'
        self.h=Mock()
        self.h.send=lambda body,code=200:(code,body)
        self.ident=self.api('',{'project':'屋面 / 样例工程','count':12})[1]['id']
    def api(self,suffix,data=None):
        route=uploads.PREFIX+('/'+self.ident+suffix if suffix else '')
        return uploads.handle(self.h,self.imports,route,self.sid,data or {})
    def put(self,i,blob=None,name='同名照片.JPG'):
        blob=photo(i) if blob is None else blob
        self.h.headers={'X-Photo-Name':quote(name),'Content-Length':str(len(blob))}
        self.h.rfile=BytesIO(blob)
        return self.api('/photos/'+str(i))
    def batch(self):
        for i in range(8):self.assertEqual(self.put(i)[0],200)
    def test_source_to_queue(self):
        before=runs.flights()
        self.batch()
        self.assertEqual(before,runs.flights())
        self.assertEqual(self.api('/finish',dict(count=9))[0],422)
        code,flight=self.api('/finish',dict(count=8))
        self.assertEqual((code,flight['count'],flight['epsg']),(200,8,32649))
        self.assertEqual(self.api('/finish',dict(count=8))[1],flight)
        self.assertEqual(runs.flights()[self.ident],flight)
        self.assertEqual(self.api('/discard')[0],409)
        self.assertEqual(self.put(1)[0],409)
        cfg=catalog.import_config(self.imports,self.ident)
        self.assertEqual(set(cfg),{'images','hashes'})
        self.assertEqual(len(job.sources(cfg)),8)
        folder=Path(cfg['images'])
        self.assertEqual((folder/'photo00000.jpg').read_bytes(),photo(0))
        runs.write(self.root/'worker.json',dict(at=runs.time.time(),limit=5500,used=10,available=6000,cpu=4))
        self.assertFalse(runs.requests(self.root))
        code,item=runs.submit(self.root,dict(flight=self.ident,level=2))
        self.assertEqual(code,202)
        def fake(dest,metadata):
            actual=runs.read(dest/'run.json')
            self.assertEqual(actual['id'],self.ident)
            self.assertEqual(actual['images'],cfg['images'])
            self.assertEqual(actual['epsg'],32649)
            self.assertTrue(set(actual).isdisjoint({'adapter','scene','marks'}))
            self.assertEqual(len(job.sources(actual)),8)
            return ['fake']
        with patch.object(runs,'memory',return_value=dict(limit=5500,used=10,available=6000,cpu=4)), patch.object(runs.subprocess,'Popen') as stub:
            stub.return_value.poll.return_value=1
            stub.return_value.returncode=1
            runs.run_next(self.root,fake)
            stub.assert_called_once()
        self.assertEqual(runs.read(runs.requests(self.root)[0])['status'],'failed')
        (folder/'photo00000.jpg').write_bytes(b'changed')
        with self.assertRaises(ValueError):job.sources(cfg)
        Path(cfg['hashes']).write_bytes(b'changed')
        self.assertFalse(runs.flights()[self.ident]['buildable'])
        with self.assertRaises(ValueError):catalog.import_config(self.imports,self.ident)
    def test_invalid_photos(self):
        for raw in [b'bad',photo(0)[:-20],photo(0,gps=False)]:
            self.assertEqual(self.put(0,raw)[0],422)
        self.assertEqual(self.put(0)[0],200)
        self.assertEqual(self.put(1,photo(0))[0],422)
        self.assertEqual(self.put(1,photo(1,model='B'))[0],422)
        self.assertEqual(self.put(1,photo(1,dimensions=(240,320)))[0],422)
        self.assertEqual(self.put(1,name='../x.jpg')[0],422)
        self.assertEqual(self.put(12)[0],400)
        self.assertEqual(self.api('/finish',dict(count=1))[0],422)
        self.assertNotIn(self.ident,runs.flights())
    def test_retry_and_discard(self):
        self.assertEqual(self.put(0)[0],200)
        self.assertEqual(self.put(0)[1]['received'],1)
        self.assertEqual(self.put(0,photo(1))[0],409)
        self.sid='other'
        self.assertEqual(self.put(1)[0],403)
        self.assertEqual(self.api('/discard')[0],403)
        self.sid='test-session'
        self.assertEqual(self.api('/discard')[0],200)
        self.assertEqual(list(self.imports.iterdir()),[])
    def test_limits(self):
        for n in [0,7,2001,True,9.0]:
            self.assertEqual(self.api('',dict(project='x',count=n))[0],422)
        self.disk.return_value.free=100
        self.assertEqual(self.put(0)[0],507)
        self.assertEqual(self.api('',dict(project='x',count=11))[0],507)
        self.assertFalse(runs.requests(self.root))

if __name__=='__main__':main()
