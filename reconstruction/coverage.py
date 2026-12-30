"""Full-extent survey mesh from an existing camera solution and dense points.

The local terrain is sampled at 0.5 m. Distant gaps remain open. Reviewed
overhangs may be supplied separately with a footprint and elevation evidence.
"""
from pathlib import Path
import json
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
import cv2 as cv
import pycolmap as col

from survey import grid, fill
from stereo import clouds
from bundle import Scene


class Coverage:
    def __init__(self, source, output, originals, config):
        self.out=output
        self.cfg=config.copy()
        self.texture=config.get('texture',2048)
        self.automatic=config.get('automatic',False)
        self.origin=np.zeros(3)
        self.cloud,_=clouds(source/'points.ply')
        if self.automatic:
            from roof_detail import axes
            self.rot=axes(self.cloud)
        else:
            self.rot=np.array(config.get('axes',np.eye(3)))
        if not np.allclose(self.rot@self.rot.T,np.eye(3)) or not np.allclose(self.rot[2],[0,0,1]):
            raise ValueError('Invalid scene axes')
        inventory=json.loads((source/'inventory.json').read_text())
        self.rtc=np.array(inventory['rtc'])
        self.names=inventory['source']
        self.originals=originals
        self.rec=col.Reconstruction(source/'metric')
        self.views=sorted(self.rec.images.values(),key=lambda v:v.name)
        self.cam=np.array([v.projection_center() for v in self.views])@self.rot.T
        self.look=np.array([v.cam_from_world().rotation.matrix()[2] for v in self.views])@self.rot.T
        self.aim=self.cam[:,:2]-self.look[:,:2]*(self.cam[:,2:]-10)/np.minimum(self.look[:,2:],-.1)
        self.tree=cKDTree(self.aim)
        self.cloud=self.cloud@self.rot.T
        lo,hi=np.percentile(self.cloud[:,:2],[.05,99.95],axis=0)
        start=np.floor(lo-2).astype(int)
        stop=np.ceil(hi+2).astype(int)
        self.x0,self.y0=start
        self.x1,self.y1=stop
        self.x0,self.y0,self.x1,self.y1=map(int,(self.x0,self.y0,self.x1,self.y1))
        if max(stop-start)>650 and not self.automatic:
            raise ValueError('Split larger surveys into tiles')
        self.w,self.h=stop-start
        self.step=max(.5, np.ceil(max(self.w,self.h)/650)*.5)
        self.source_ids=set()
        self.uncovered=0
        self.estimated_edges=0
        self.read_count=0
        self.interpolated=0
        self.shelf=None

    def world(self,p):
        return p@self.rot

    def heights(self):
        pos=np.floor((self.cloud[:,:2]-[self.x0,self.y0])/self.step).astype(int)
        w,h=int(np.ceil(self.w/self.step)),int(np.ceil(self.h/self.step))
        self.x1,self.y1=self.x0+w*self.step,self.y0+h*self.step
        self.w,self.h=w*self.step,h*self.step
        inside=(pos[:,0]>=0)&(pos[:,0]<w)&(pos[:,1]>=0)&(pos[:,1]<h)
        self.raw=grid(*pos[inside].T,self.cloud[inside,2],w,h,.65)
        self.observed=np.isfinite(self.raw)
        self.distance=ndi.distance_transform_edt(~self.observed)*self.step
        dense=fill(self.raw)
        clean=ndi.median_filter(dense,3)
        self.elevation=np.where(abs(dense-clean)<.55,clean,dense)
        # Local plane fitting is restricted to enclosed roof gaps. No survey-wide extension.
        missing=(~self.observed).astype('u1')
        regions,labels,stats,_=cv.connectedComponentsWithStats(missing,8)
        for label in range(1,regions):
            x,y,wid,hei,n=stats[label]
            if n<16 or n>5000 or min(x,y)==0 or x+wid>=w or y+hei>=h:
                continue
            region=labels[y-2:y+hei+2,x-2:x+wid+2]==label
            if min(x,y)<2 or x+wid>w-2 or y+hei>h-2:continue
            ring=ndi.binary_dilation(region,iterations=2)&~region
            z=self.raw[y-2:y+hei+2,x-2:x+wid+2][ring]
            r,c=np.where(ring)
            valid=np.isfinite(z)
            if valid.sum()<15 or np.percentile(z[valid],15)<5:continue
            matrix=np.c_[c[valid],r[valid],np.ones(valid.sum())]
            fit=np.linalg.lstsq(matrix,z[valid],rcond=None)[0]
            err=np.abs(matrix@fit-z[valid])
            if np.percentile(err,80)>.48 or np.linalg.norm(fit[:2])>.15:continue
            rows,cols=np.where(region)
            self.elevation[y-2+rows,x-2+cols]=fit[0]*cols+fit[1]*rows+fit[2]
            self.distance[y-2+rows,x-2+cols]=0
            self.interpolated+=int(n)
        self.valid=self.distance<=1.35
        clean=ndi.median_filter(self.elevation,3)
        isolated=np.abs(clean-self.elevation)>3
        self.elevation[isolated]=clean[isolated]
        self.in_tile=int(inside.sum())
        self.extent=np.array([self.x0,self.y0,self.x1,self.y1])
        if self.automatic:
            from roof_detail import bridge_roofs, reject_spikes, regularize_roofs
            self.spikes=reject_spikes(self.elevation,self.step)
            self.restored=bridge_roofs(self.elevation,self.raw,self.valid,self.step)
            if self.step<=.5:
                self.detect_band()
            self.regularized=regularize_roofs(self.elevation,self.raw,self.valid,self.step,getattr(self,'shelf_mask',None))
        if 'roof_regions' in self.cfg:
            self.restore_roofs()
        if 'canopy' in self.cfg and self.shelf is None:
            self.fit_canopy()

    def detect_band(self):
        from roof_detail import lower_roof
        candidates = []
        for quarter in range(4):
            hit = lower_roof(np.rot90(self.elevation, quarter), np.rot90(self.raw, quarter), self.step)
            if hit is not None:
                candidates.append((hit, quarter))
        if not candidates:
            return
        band, quarter = max(candidates, key=lambda item: item[0][0])
        if quarter:
            basis = np.linalg.matrix_power(np.array([[0,1,0],[-1,0,0],[0,0,1]]), quarter)
            self.rot = basis @ self.rot
            self.cloud = self.cloud @ basis.T
            self.cam = self.cam @ basis.T
            self.look = self.look @ basis.T
            self.aim = self.aim @ basis[:2,:2].T
            self.tree = cKDTree(self.aim)
            self.raw = np.rot90(self.raw, quarter).copy()
            self.elevation = np.rot90(self.elevation, quarter).copy()
            self.valid = np.rot90(self.valid, quarter).copy()
            self.observed = np.isfinite(self.raw)
            self.x0, self.y0 = np.min(np.array([[self.x0,self.y0],[self.x1,self.y1]]) @ basis[:2,:2].T, axis=0).tolist()
            self.h, self.w = (np.array(self.raw.shape)*self.step).astype(int).tolist()
            self.x1, self.y1 = self.x0+self.w, self.y0+self.h
            self.extent = np.array([self.x0,self.y0,self.x1,self.y1])
        support, left, right, a, b = band
        rear, front = self.y0 + (np.array([a,b])+1)*self.step
        start, stop = self.x0 + np.array([left,right])*self.step
        region = self.raw[a+3:b-2,left:right]
        roof = float(np.nanmedian(region))
        high = float(np.nanmedian(self.raw[a-6:a-2,left:right]))
        low = float(np.nanmedian(self.raw[b+3:b+7,left:right]))
        if not (low+2.5 < roof < high-1.8):
            return
        outline = [[start,rear],[stop,rear],[stop,front],[start,front]]
        self.cfg['canopy'] = dict(outline=outline, sample_height=roof,
            wall=dict(roof_z=high, ground_z=low, visible_z=roof))
        try:
            self.fit_canopy()
        except ValueError:
            self.cfg.pop('canopy')
            return
        self.canopy_evidence.update(outline=outline, paired_columns=int(support), automatic=True)
        self.cfg['views'] = [
            dict(label='总览',eye=[self.w*.62,-self.h*1.2,self.w],target=[0,0,roof]),
            dict(label='俯视',eye=[0,-.1,max(self.w,self.h)*1.4],target=[0,0,roof]),
            dict(label='棚架',eye=[(start+stop)/2,front+(stop-start)*.52,roof+36],
                target=[(start+stop)/2,(rear+front)/2,roof]),
            dict(label='棚架近看',eye=[start+(stop-start)*.3,front+36,roof+11],
                target=[start+(stop-start)*.3,(rear+front)/2,roof])]

    def restore_roofs(self):
        # Only interpolate inside a reviewed roof outline. Fit local height profiles
        # from the observed rows instead of spanning unsupported gaps at the site edge.
        self.restored=0
        for outline in self.cfg['roof_regions']:
            mask=np.zeros(self.raw.shape,'u1')
            poly=np.asarray(outline)
            cv.fillPoly(mask,[np.rint((poly-[self.x0,self.y0])/self.step-.5).astype('i')],1)
            zone=mask.astype(bool)
            z=np.where(zone,self.raw,np.nan)
            centers=np.flatnonzero(zone.any(axis=1))
            for r in centers:
                row=z[r]
                valid=np.isfinite(row)
                if valid.sum()<20:continue
                med=np.median(row[valid])
                if med<5:continue
                # Long strips of low-texture sheet metal may have no stereo samples.
                # Use bracketing cells from the same strip and cap the inferred profiles.
                coords=np.flatnonzero(valid & (abs(row-med)<1.8))
                if len(coords)<20:continue
                inside=np.flatnonzero(zone[r])
                approx=np.interp(inside,coords,row[coords])
                replace=~self.observed[r,inside] | (abs(row[inside]-approx)>1.5)
                self.elevation[r,inside[replace]]=approx[replace]
                self.valid[r,inside]=True
                self.restored+=int(replace.sum())
            # Reject isolated height spikes while retaining genuine changes at ridges.
            smooth=ndi.median_filter(self.elevation,3)
            self.elevation[zone]=smooth[zone]

    def fit_canopy(self):
        spec=self.cfg['canopy']
        poly=np.array(spec['outline'])
        x,y,z=self.cloud.T
        core=(x>poly[:,0].min()+3)&(x<poly[:,0].max()-10)&(y>poly[:,1].min()+1)&(y<poly[:,1].max()-1)
        core&=np.abs(z-spec['sample_height'])<1.25
        if core.sum()<100:raise ValueError('Insufficient canopy evidence')
        a=np.c_[x[core],y[core],np.ones(core.sum())]
        coeff=np.linalg.lstsq(a,z[core],rcond=None)[0]
        for _ in range(5):
            weight=np.minimum(1,.24/np.maximum(.001,abs(a@coeff-z[core])))
            coeff=np.linalg.lstsq(a*weight[:,None],z[core]*weight,rcond=None)[0]
        if self.automatic and (np.linalg.norm(coeff[:2])>.25 or np.median(abs(a@coeff-z[core]))>.45):
            raise ValueError('Lower roof does not have a coherent plane')
        self.shelf=(poly,coeff)
        self.canopy_evidence=dict(points=int(core.sum()),coeff=coeff.tolist(),
            residual_m=float(np.median(abs(a@coeff-z[core]))))
        mask=np.zeros(self.raw.shape,'u1')
        cv.fillPoly(mask,[np.rint((poly-[self.x0,self.y0])/self.step-.5).astype('i')],1)
        if self.automatic:
            # The fitted band uses cell boundaries. Rasterising rounded vertex
            # coordinates can remove an extra row or column at an even index.
            left,rear=np.rint((poly.min(0)-[self.x0,self.y0])/self.step).astype(int)
            right,front=np.rint((poly.max(0)-[self.x0,self.y0])/self.step).astype(int)
            mask.fill(0)
            mask[rear:front,left:right]=1
        rr,cc=np.where(mask)
        self.elevation[rr,cc]=coeff[0]*(self.x0+(cc+.5)*self.step)+coeff[1]*(self.y0+(rr+.5)*self.step)+coeff[2]
        self.valid[rr,cc]=True
        self.shelf_mask=mask.astype(bool)
        if spec.get('wall'):
            # Keep the canopy open underneath. Remove slope interpolation along the
            # eave and join the adjoining roof and ground to the observed wall line.
            wall=spec['wall']
            y0,y1=poly[:,1].min(),poly[:,1].max()
            yy,xx=np.indices(self.raw.shape)
            xx=self.x0+(xx+.5)*self.step
            yy=self.y0+(yy+.5)*self.step
            front=(yy>=y1-.6)&(yy<y1+1.6)&(xx>=poly[0,0])&(xx<=poly[2,0])
            self.elevation[front]=wall['ground_z']
            self.valid[front]=True
            back=(yy>y0-2.1)&(yy<y0)&(xx>=poly[0,0])&(xx<=poly[1,0])
            self.elevation[back]=wall['roof_z']
            self.valid[back]=True
            self.shelf_mask|=front&(yy<y1)
            self.shelf_mask|=back&(yy>y0-.5)

    def project(self,index,points):
        v=self.views[index]
        a=v.camera
        f,cx,cy,k1,k2=a.params
        pos=(points-self.cam[index])@(v.cam_from_world().rotation.matrix()@self.rot.T).T
        norm=pos[...,:2]/np.maximum(pos[...,2:],1e-6)
        r=(norm*norm).sum(-1)
        return (norm*(f*(1+r*(k1+r*k2)))[...,None]+[cx,cy])/[a.width,a.height]

    def image(self,k):
        self.read_count+=1
        path=self.originals/self.names[self.views[k].name]
        pic=cv.imread(str(path),cv.IMREAD_REDUCED_COLOR_2)
        if pic is None:raise ValueError(path.name)
        return pic

    def texture_tile(self,points,valid,filename):
        h,w=valid.shape
        image=np.full((h,w,3),125,'u1')
        # Select a near-normal view per small patch, keeping each patch inside its photograph.
        assignments={}
        for y in range(0,h,80):
            for x in range(0,w,80):
                tile=points[y:y+80,x:x+80]
                if not valid[y:y+80,x:x+80].any():continue
                mid=tile[len(tile)//2,tile.shape[1]//2]
                _,ids=self.tree.query(mid[:2],k=min(14,len(self.views)))
                samples=tile[::max(1,len(tile)-1),::max(1,tile.shape[1]-1)]
                best=None
                if filename=='wall':
                    # Favor unobstructed oblique views facing the higher wall.
                    offset=self.cam-mid
                    facing=offset[:,1]/np.maximum(np.linalg.norm(offset,axis=1),.01)
                    ids=np.argsort(np.linalg.norm(offset[:,:2],axis=1)-facing*offset[:,2])[:48]
                for index in ids:
                    uv=self.project(index,samples)
                    edge=np.max(abs(uv-.5))
                    if edge>.494:continue
                    distance=np.linalg.norm(self.cam[index,:2]-mid[:2])
                    score=distance+abs(self.look[index,2]+1)*55+edge*10
                    if filename=='wall':
                        if facing[index]<.15:continue
                        score=distance*.2-facing[index]*100+edge*20
                    if best is None or score<best[0]:best=(score,index)
                if best is not None:assignments.setdefault(best[1],[]).append((y,x))
                else:self.uncovered+=int(valid[y:y+80,x:x+80].sum())
        for k,tiles in assignments.items():
            pic=self.image(k)
            self.source_ids.add(int(k))
            for y,x in tiles:
                tile=points[y:y+80,x:x+80]
                uv=self.project(k,tile)
                pixels=cv.remap(pic,(uv*pic.shape[1::-1]-.5).astype('f4'),None,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
                image[y:y+80,x:x+80]=pixels
        cv.imwrite(str(self.out/(filename+'.jpg')),image,[1,94])

    def step_edges(self, scene, points, uv, valid, faces, texture):
        """Separate supported vertical breaks from ramps in the surface grid."""
        from roof_detail import vertical_breaks
        z=points[...,2]
        rows, cols = z.shape
        breaks = vertical_breaks(z,valid)
        cut = np.zeros((rows-1,cols-1),bool)
        for direction, mask in enumerate(breaks):
            # Leave ambiguous corners intact.
            mask &= ~breaks[1-direction] & ~cut
            i,j=np.nonzero(mask)
            if not len(i):continue
            cut[i,j]=True
            self.estimated_edges+=len(i)
            # Put the upper and lower edges at the same XY, preserving both heights.
            if direction==0:
                corners = [[0,0],[0,1],[1,1],[1,0]]
            else:
                corners = [[0,0],[1,0],[1,1],[0,1]]
            pos=np.stack([points[i+r,j+c] for r,c in corners],axis=1)
            tex=np.stack([uv[i+r,j+c] for r,c in corners],axis=1)
            mid=(pos[:,:2]+pos[:,[3,2]])/2
            low=mid.copy()
            mid[:,:,2]=pos[:,:2,2]
            low[:,:,2]=pos[:,[3,2],2]
            panel=np.concatenate([pos[:,:2],mid,low,pos[:,[3,2]]],axis=1)
            # Avoid sampling the sloping texture across the vertical gap.
            ab=np.concatenate([tex[:,:2],tex[:,:2],tex[:,[3,2]],tex[:,[3,2]]],axis=1)
            roof_tri=np.array([[0,1,3],[0,3,2],[4,5,7],[4,7,6]])
            wall_tri=np.array([[2,3,5],[2,5,4]])
            offsets=np.arange(len(i))[:,None,None]*8
            scene.add('Terrain',panel,ab,roof_tri+offsets,texture)
            scene.add('InferredWalls',panel,ab,wall_tri+offsets,texture)
            # Stitch the ends to the unsplit triangles beside a break.
            along=1-direction
            for end,delta in ((0,-1),(1,1)):
                cap = ~np.roll(mask,-delta,axis=along)[i,j]
                cap &= (np.array([i,j])[along]+delta>=0)
                cap &= (np.array([i,j])[along]+delta<mask.shape[along])
                if not cap.any():continue
                tri=np.array([[0,2,4],[0,4,6]])+end
                scene.add('InferredWalls',panel[cap],ab[cap],tri+np.arange(cap.sum())[:,None,None]*8,texture)
        idx=faces.min(axis=1)
        return faces[~cut[idx//cols,idx%cols]]

    def mesh(self,scene):
        h,w=self.raw.shape
        # Two tiles along each axis retain the full footprint.
        for row in range(2):
            for col in range(2):
                y0,y1=row*(h//2),(row+1)*(h//2)
                x0,x1=col*(w//2),(col+1)*(w//2)
                y1+=int(row==0);x1+=int(col==0)
                z=self.elevation[y0:y1,x0:x1]
                ok=self.valid[y0:y1,x0:x1]
                rows,cols=z.shape
                y,x=np.indices(z.shape,dtype='f4')
                points=np.stack([self.x0+(x+x0+.5)*self.step,self.y0+(y+y0+.5)*self.step,z],-1)
                uv=np.stack([x/(cols-1),y/(rows-1)],-1)
                yy,xx=np.indices((self.texture,self.texture),dtype='f4')
                xx*= (cols-1)/(self.texture-1)
                yy*= (rows-1)/(self.texture-1)
                texture_z=cv.remap(z,xx,yy,cv.INTER_LINEAR)
                texture_pts=np.stack([self.x0+(xx+x0+.5)*self.step,self.y0+(yy+y0+.5)*self.step,texture_z],-1)
                texture_valid=cv.remap(ok.astype('u1'),xx,yy,cv.INTER_NEAREST)>0
                texture=f'survey-{row}-{col}'
                self.texture_tile(texture_pts,texture_valid,texture)
                grid=np.arange(z.size).reshape(z.shape)
                left=grid[:-1,:-1].ravel()
                cells=np.stack([left,left+1,left+cols,left+cols+1],1)
                triangles=np.vstack([cells[:,[0,1,3]],cells[:,[0,3,2]]])
                faces=triangles[ok.ravel()[triangles].all(1)]
                if self.shelf is not None:
                    shelf=self.shelf_mask[y0:y1,x0:x1].ravel()
                    faces=faces[~shelf[faces].any(1)]
                if self.automatic:
                    eligible=ok if self.shelf is None else ok & ~shelf.reshape(ok.shape)
                    faces=self.step_edges(scene,points,uv,eligible,faces,texture)
                used=np.unique(faces)
                remap=np.zeros(z.size,'i')
                remap[used]=np.arange(len(used))
                scene.add('Terrain',points.reshape(-1,3)[used],uv.reshape(-1,2)[used],remap[faces],texture)
                del texture_pts,texture_z,texture_valid,xx,yy
        if self.shelf is not None:self.canopy(scene)

    def join_band_sides(self, scene, poly, coef, lo, hi):
        # Join to measured terrace cells, leaving a free edge if the level changes.
        rows = np.arange(len(self.raw))
        y = self.y0 + (rows+.5)*self.step
        for side, sign in [(lo[0],-1),(hi[0],1)]:
            col = int(round((side-self.x0)/self.step)) + min(0, sign)
            if not 0<=col<self.raw.shape[1]:
                continue
            x = self.x0 + (col+.5)*self.step
            z = coef[0]*side+coef[1]*y+coef[2]
            support = (y>=lo[1]) & (y<=hi[1]) & self.valid[:,col]
            support &= abs(self.elevation[:,col]-z)<.95
            support &= ~self.shelf_mask[:,col]
            ids = np.flatnonzero(support[:-1]&support[1:])
            if not len(ids):
                continue
            near = np.c_[np.full(len(y),side),y,z]
            far = np.c_[np.full(len(y),x),y,self.elevation[:,col]]
            points = np.stack([near[ids],near[ids+1],far[ids+1],far[ids]],axis=1)
            uv = np.clip((points[:,:,:2]-lo)/(hi-lo),0,1)
            tri = np.array([[0,1,2],[0,2,3]]) + np.arange(len(ids))[:,None,None]*4
            scene.add('Roofs',points,uv,tri,'canopy')
            first=ids[0]
            rear=first-1
            if rear>=0 and abs(y[first]-lo[1])<self.step and self.valid[rear,col]:
                upper=self.cfg['canopy']['wall']['roof_z']
                if abs(self.elevation[rear,col]-upper)<.95:
                    # Complete the junction from the upper roof to the first measured strip.
                    contact=[side,lo[1],coef[0]*side+coef[1]*lo[1]+coef[2]]
                    high=[side,y[rear],upper]
                    scene.rect('Roofs',[high,far[rear],far[first],contact],[93,137,157])
                    scene.add('Roofs',[contact,far[first],near[first]],[93,137,157],[[0,1,2]],'colors')

    def canopy(self,scene):
        poly,coef=self.shelf
        # Use the measured sloping roof, with a thin edge and a separately toggleable support layer.
        lo,hi=poly.min(0),poly.max(0)
        x,y=np.meshgrid(np.linspace(lo[0],hi[0],self.texture),np.linspace(lo[1],hi[1],256))
        pts=np.stack([x,y,x*coef[0]+y*coef[1]+coef[2]],-1)
        self.texture_tile(pts,np.ones(x.shape,bool),'canopy')
        roof=np.c_[poly,poly@coef[:2]+coef[2]]
        uv=(poly-lo)/(hi-lo)
        from bundle import triangulate
        scene.add('Roofs',roof,uv,triangulate(poly),'canopy')
        if self.automatic:
            self.join_band_sides(scene,poly,coef,lo,hi)
        for l,r in zip(roof,np.roll(roof,-1,0)):
            scene.rect('Roofs',[l,r,r-[0,0,.16],l-[0,0,.16]],[90,120,130])
        # Visible tie geometry is recorded separately from the surveyed roof plane.
        # The junction elevations are supplied by the reviewed multi-view controls.
        if 'wall' in self.cfg['canopy']:
            self.wall(scene,poly,coef)
        if not self.cfg['canopy'].get('ties_x'):
            return
        controls=self.cfg['canopy']['support_control']
        for x in self.cfg['canopy'].get('ties_x',[]):
            y0=lo[1]
            y1=hi[1]-controls['eave_inset']
            if cv.pointPolygonTest(poly.astype('f4'),(float(x),float(y1)),False)<0:continue
            z=coef[0]*x+coef[1]*y1+coef[2]
            for a,b,color in [([x,y0,controls['wall_z']],[x,y0+controls['junction_offset'],controls['junction_z']],[180,186,183]),
                              ([x,y0+controls['junction_offset'],controls['junction_z']],[x,y1,z+.08],[99,75,61]),
                              ([x,y0+controls['junction_offset'],controls['junction_z']],[x,y0+controls['junction_offset'],coef[0]*x+coef[1]*(y0+controls['junction_offset'])+coef[2]],[87,72,63])]:
                v=np.array([.07,0,0])
                scene.rect('CanopySupports',[a-v,b-v,b+v,a+v],color)
                v=np.array([0,0,.07])
                scene.rect('CanopySupports',[a-v,b-v,b+v,a+v],color)

    def wall(self,scene,poly,coef):
        wall=self.cfg['canopy']['wall']
        x0,x1=poly[0,0],poly[1,0]
        y=poly[0,1]
        upper=wall['roof_z']
        lower=wall['ground_z']
        def slab(z0,z1):
            return np.array([[x0,y,z0],[x1,y,z0],[x1,y,z1],[x0,y,z1]])
        # The upper window band is visible in oblique aerial frames.
        # Under the canopy the wall and paving are inferred from the adjacent edges.
        u,v=np.meshgrid(np.linspace(x0,x1,self.texture),np.linspace(upper,wall['visible_z'],64))
        points=np.stack([u,np.full_like(u,y),v],axis=-1)
        self.texture_tile(points,np.ones(u.shape,bool),'wall')
        scene.add('Walls',slab(upper,wall['visible_z']),[[0,0],[1,0],[1,1],[0,1]],
                  [[0,1,2],[0,2,3]],'wall')
        scene.rect('Inferred',[*slab(wall['visible_z'],lower)],[81,100,108])
        floor=np.c_[poly,np.full(len(poly),lower)]
        floor[2:,1]+=.45
        floor[:2,1]-=.6
        scene.rect('Inferred',floor,[97,98,94])
        # Structural thickness is estimated. The underside remains open at the road.
        cover=np.c_[poly,poly@coef[:2]+coef[2]-.16]
        scene.rect('Roofs',cover,[77,92,101])
        # Close narrow gaps between grid centers and the agreed survey boundary.
        scene.rect('Roofs',[[x0,y-1.4,upper],[x1,y-1.4,upper],[x1,y,upper],[x0,y,upper]],[98,147,174])

def build(source,output,originals,config,phase=None):
    cv.setNumThreads(2)
    if phase is None:
        def phase(name, fn, **kwargs):
            fn()
    def terrain():
        nonlocal model
        model=Coverage(source,output,originals,config)
        model.heights()
    def texture():
        nonlocal scene
        scene=Scene(model)
        model.mesh(scene)
    def export():
        a=model
        scene.export()
        record=json.loads((output/'manifest.json').read_text())
        report=dict(bounds=a.extent.tolist(),originals=len(a.views),points=len(a.cloud),points_in_extent=a.in_tile,
                    resolution_m=a.step,observed_cells=int(a.observed.sum()),interpolated_cells=a.interpolated,
                    valid_cells=int(a.valid.sum()),texture_sources=sorted(a.source_ids),missing_texels=a.uncovered,
                    canopy=getattr(a,'canopy_evidence',None),field_verified=False,
                    inferred_roof_cells=getattr(a,'restored',0),vertical_breaks=a.estimated_edges,
                    rejected_spikes=getattr(a,'spikes',0),regularized_cells=getattr(a,'regularized',0),**record)
        (output/'coverage.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
    model=scene=None
    phase('terrain',terrain)
    phase('texture',texture,outputs=())
    phase('export',export,outputs=('scene.glb','manifest.json','coverage.json'))
    return json.loads((output/'coverage.json').read_text())
