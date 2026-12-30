from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from test_imports import photo
import nas_library as library
import runs,worker_albums
from reconstruction import job


class Library(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/'library'/'航拍'/'航拍'
        self.folder.mkdir(parents=True)
        self.store=self.root/'imports'
        self.enterContext(patch.object(library,'ROOT',self.root/'library'))
        self.enterContext(patch.object(runs,'IMPORTS',self.store))
        for i in range(10):
            (self.folder/f'{i}.JPG').write_bytes(photo(i))
        (self.folder/'alias.jpg').symlink_to(self.folder/'0.JPG')
        (self.folder.parent/'alias').symlink_to(self.folder)
        self.key=next(iter(library.folders()))
        self.endpoint=library.PREFIX+'/'+self.key
        self.items=self.call(self.endpoint)[1]
        self.data=dict(project='测试',photos=[x['id'] for x in self.items[1:9]])

    def send(self,content,code=200,typ=None):return code,content
    def reject(self,code):return code,None
    def call(self,route,data=None):
        return library.handle(self,self.store,route,data is not None,data)

    def test_selected(self):
        self.assertEqual(len(self.items),10)
        self.assertEqual(len(library.folders()),1)
        self.assertEqual(self.call(self.endpoint+'/'+self.items[0]['id'])[0],200)
        code,flight=self.call(self.endpoint,self.data)
        self.assertEqual((code,flight['count']),(201,8))
        ident=flight['id']
        self.assertEqual(self.call(self.endpoint,self.data)[1]['id'],ident)
        self.assertEqual(runs.flights()[ident],flight)
        cfg=library.config(self.store,ident)
        self.assertEqual(Path(cfg['images']),self.folder)
        self.assertEqual(set(job.sources(cfg)),{f'{i}.JPG' for i in range(1,9)})
        self.assertFalse(list(self.store.rglob('*.JPG')))
        self.assertEqual(len(worker_albums.album(ident,flight,None)[2]),8)
        self.assertFalse(runs.requests(self.root))
        (self.folder/'1.JPG').write_bytes(photo(11))
        with self.assertRaises(ValueError):job.sources(cfg)

    def test_review_uses_only_registered_originals(self):
        _,flight=self.call(self.endpoint,self.data)
        root=self.root/'scenes'
        ident='1234567890abcdef'
        folder=root/flight['id']/ident
        folder.mkdir(parents=True)
        state=dict(id=ident,flight=flight['id'],status='done')
        runs.write(folder.with_suffix('.request'),state)
        runs.write(folder/'progress.json',dict(state,solve=dict(registered=8),
                    manifest_sha256=flight['manifest_sha256']))
        runs.write(folder/'review.json',dict(frames=[dict(name=f'{i}.JPG') for i in range(1,9)]))
        prefix='/device/survey/'+flight['id']+'/'+ident+'/'
        def get(name):
            return runs.api(self,root,prefix+name,False,{},None)
        self.assertEqual(get('photo-0.jpg'),(200,photo(1)))
        self.assertEqual(get('photo-8.jpg')[0],404)
        self.assertEqual(get('photo-../0.jpg')[0],404)
        self.assertEqual(get('review.json')[0],200)
        (self.folder/'1.JPG').write_bytes(photo(20))
        self.assertEqual(get('photo-0.jpg')[0],409)
        runs.write(folder.with_suffix('.request'),dict(state,status='running'))
        self.assertEqual(get('review.json')[0],404)

    def test_reject(self):
        self.assertEqual(self.call(library.PREFIX+'/../unknown')[0],404)
        self.assertEqual(self.call(self.endpoint,dict(self.data,photos=['../a']*8))[0],422)
        self.assertEqual(self.call(self.endpoint,dict(self.data,photos=self.data['photos'][:7]))[0],422)
        (self.folder/'1.JPG').write_bytes(photo(12))
        self.assertEqual(self.call(self.endpoint,self.data)[0],409)
        self.assertFalse(library.list_selections(self.store))
