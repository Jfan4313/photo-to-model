"""Geometry and input checks independent of any flight or project layout."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np
from PIL import Image
from bundle import triangulate
from flight import inventory
from survey import roof_profile, Survey, clip_box
from surfaces import split, polygons

class Geometry(unittest.TestCase):
    def test_terrace_preserves_roof_and_gap(self):
        from roof_detail import lower_roof, bridge_roofs, reject_spikes
        z=np.zeros((160,260),'f4')
        z[20:65,15:230]=13
        z[65:96,15:230]=7
        raw=z.copy()
        z[30,40]=43
        self.assertEqual(reject_spikes(z,.5),1)
        self.assertEqual(z[30,40],13)
        band=lower_roof(z,raw,.5)
        self.assertEqual(band[1:],(15,230,64,95))
        self.assertIsNone(lower_roof(z, np.where(z==7,np.nan,raw), .5))
        raw[40:44,40:53]=np.nan
        mask=np.isfinite(raw)
        self.assertGreater(bridge_roofs(z,raw,mask,.5),0)
        self.assertTrue(mask[40:44,40:53].all())
        raw[40:44,228:235]=np.nan
        mask=np.isfinite(raw)
        bridge_roofs(z,raw,mask,.5)
        self.assertFalse(mask[40:44,228:235].any())

    def test_roof_interior_fit_preserves_edges_and_missing_cells(self):
        from roof_detail import regularize_roofs
        rng=np.random.default_rng(3)
        y,x=np.indices((160,220))
        z=np.where(y>35,12+.035*y,0.).astype('f4')
        z[60:75,40:150]+=2.5
        z[40:65,168:178]=8
        raw=z+rng.normal(0,.11,z.shape).astype('f4')
        valid=np.ones(z.shape,bool)
        valid[90:110,90:100]=False
        raw[~valid]=np.nan
        surface=raw.copy()
        surface[~valid]=z[~valid]
        original=surface.copy()
        count=regularize_roofs(surface,raw,valid,.5)
        self.assertGreater(count,0)
        mask=(y>117)&(y<140)&(x>15)&(x<185)
        self.assertLess(np.std((surface-z)[mask]),.035)
        self.assertTrue(np.array_equal(surface[~valid],original[~valid]))
        self.assertTrue(np.array_equal(surface[60:61,45:145],original[60:61,45:145]))
        self.assertTrue(np.array_equal(surface[33:38],original[33:38]))

    def test_vertical_break_instead_of_slope(self):
        from roof_detail import vertical_breaks
        z=np.zeros((30,32),'f4')
        z[:15]=8
        valid=np.ones_like(z,bool)
        rows,cols=vertical_breaks(z,valid)
        self.assertTrue(rows[14].all())
        self.assertFalse(cols.any())
        valid[14,10]=False
        rows,cols=vertical_breaks(z,valid)
        self.assertFalse(rows[14,9:11].any())

    def test_rotated_roofs(self):
        rng=np.random.default_rng(7)
        p=np.array([[-18.,-9.],[18.,-9.],[18.,9.],[-18.,9.]])
        uv=rng.uniform([-18.,-9.],[18.,9.],(1200,2))
        noise=rng.normal(0,.028,len(uv))
        noise[::19]+=1.8
        for angle in (0,.7,2.7):
            c,s=np.cos(angle),np.sin(angle)
            rot=np.array([[c,-s],[s,c]])
            offset=[100,-260]
            for expected,z in [('gable',12-.1*abs(uv[:,0])),('mono',12+.09*uv[:,1]),('flat',12)]:
                cloud=np.column_stack((uv@rot+offset,z+noise))
                fit=roof_profile(p@rot+offset,cloud,'auto')
                self.assertEqual(fit['type'] if fit else 'flat',expected)
                if expected=='gable':
                    self.assertAlmostEqual(fit['coeff'][-1],-.1,delta=.005)
                    self.assertEqual(fit['axis'],0)
        self.assertIsNone(roof_profile(p,cloud[:30],'auto'))

    def test_concave_footprint(self):
        p=np.array([[0.,0.],[4.,0.],[4.,1.],[1.,1.],[1.,4.],[0.,4.]])
        for q in (p,p[::-1]):
            tri=q[triangulate(q)]
            area=sum(abs(np.linalg.det(t[1:]-t[0]))/2 for t in tri)
            self.assertAlmostEqual(area,7.)
        halves=split(p,np.array([1.,0.]),2.)
        self.assertEqual(len(halves),2)

    def test_tile_cut_is_not_a_wall(self):
        from types import SimpleNamespace
        p=clip_box([[5,-3],[13,5],[5,13],[-3,5]],10,10)
        self.assertEqual(p.shape,(8,2))
        self.assertTrue(np.all((p>=0)&(p<=10)))
        block=dict(id='unit',xy=p,z=12,base=2,fit=None,method='height-component')
        a=SimpleNamespace(blocks=[block],x0=0,y0=0,x1=10,y1=10)
        walls=[q for name,q,n in polygons(a) if '.wall' in name]
        self.assertEqual(len(walls),4)
        for wall in walls:
            self.assertTrue((np.ptp(wall[:,:2],axis=0)>0).all())

    def test_clipped_gable_preserves_ridge(self):
        from types import SimpleNamespace
        frame=np.array([[5,-3],[13,5],[5,13],[-3,5]],float)
        p=clip_box(frame,10,10)
        fit=dict(frame=frame.tolist(),axis=0,type='gable',pivot=0,coeff=[7,0,0,-.2])
        block=dict(id='unit',xy=p,z=7,base=1,fit=fit,method='height-component')
        a=SimpleNamespace(blocks=[block],x0=0,y0=0,x1=10,y1=10)
        panels=[q for name,q,n in polygons(a) if '.roof' in name]
        self.assertEqual(len(panels),2)
        for q in panels:
            ridge=q[np.isclose(q[:,2],7)]
            self.assertEqual(len(ridge),2)
            np.testing.assert_allclose(ridge[:,:2].sum(1),10)

    def test_local_reflection(self):
        survey=Survey.__new__(Survey)
        survey.rot=np.array([[0.,1.,0.],[1.,0.,0.],[0.,0.,1.]])
        survey.origin=np.array([6.1,-4.2,7.])
        p=np.array([[3.,-1.,0.],[-9.,4.,7.]])
        np.testing.assert_allclose(survey.world(survey.local(p)),p)

    def test_missing_gps(self):
        with TemporaryDirectory() as d:
            Image.new('RGB',(32,32)).save(Path(d)/'arbitrary.jpg')
            with self.assertRaisesRegex(ValueError,'GPS'):
                inventory(Path(d),0)

if __name__=='__main__':
    unittest.main()
