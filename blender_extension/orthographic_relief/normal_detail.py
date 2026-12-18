"""Orthographic slope reconstruction for one explicitly selected tangent normal map."""
from dataclasses import dataclass
import math

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np


@dataclass(frozen=True)
class NormalDetailSettings:
    blur_mm: float
    height_mm: float
    mm_per_unit: float
    image: object = None
    flip_green: bool = False


def _gaussian(data, sx, sy):
    for axis, sigma in ((1, sx), (0, sy)):
        if sigma < .12:
            continue
        sigma = min(sigma, 64.)
        r = math.ceil(3 * sigma)
        t = np.arange(-r,r+1,dtype=np.float32)
        k = np.exp(-.5*(t/sigma)**2)
        k /= k.sum()
        data = np.apply_along_axis(
            lambda line: np.convolve(np.pad(line,r,mode="edge"),k,"valid"),axis,data)
    return data


def _silhouette_weight(mask, pixels):
    n = int(np.clip(pixels, 3, 32))
    inside = mask.copy()
    depth = np.zeros_like(mask,dtype=np.float32)
    hh,ww = mask.shape
    for _ in range(n):
        edge = np.pad(inside,1,mode="constant")
        inside &= (edge[:hh,1:1+ww] & edge[2:2+hh,1:1+ww] &
                   edge[1:1+hh,:ww] & edge[1:1+hh,2:2+ww] &
                   edge[:hh,:ww] & edge[:hh,2:2+ww] &
                   edge[2:2+hh,:ww] & edge[2:2+hh,2:2+ww])
        if not inside.any():
            break
        depth += inside
    t = depth/n
    return t*t*(3-2*t)


def _tangent_slopes(source,right,up,ray,u,v,mask,fade,im,flip):
    if im.source not in {"FILE","GENERATED"}:
        raise ValueError("Choose one normal-map image; tiled, sequence and movie images are not supported")
    if not im.colorspace_settings.is_data:
        raise ValueError("Set the normal map image Color Space to Non-Color before generating")
    tw,th = im.size[:]
    if min(tw,th) <= 0 or tw*th > 4096**2:
        raise ValueError("Load an available normal map up to 4096 x 4096")
    ee=source.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me=ee.to_mesh(preserve_all_data_layers=True,depsgraph=bpy.context.evaluated_depsgraph_get())
    if me is None:
        raise ValueError("Could not evaluate the source mesh")
    try:
        if not me.uv_layers.active:
            raise ValueError("Normal detail needs an active UV map on the source mesh")
        me.calc_loop_triangles()
        me.calc_tangents(uvmap=me.uv_layers.active.name)
        w=ee.matrix_world
        m=w.to_3x3()
        vm=m.inverted().transposed()
        verts=[w@a.co for a in me.vertices]
        xyz=np.asarray([tuple(q) for q in verts])
        tri=np.asarray([tuple(q.vertices) for q in me.loop_triangles])
        loops=np.asarray([tuple(q.loops) for q in me.loop_triangles])
        uv=np.asarray([tuple(a.uv) for a in me.uv_layers.active.data])
        nn=np.asarray([tuple(vm @ a.vector) for a in me.corner_normals])
        tt=np.asarray([tuple(m @ a.tangent) for a in me.loops])
        ss=np.asarray([a.bitangent_sign for a in me.loops]) * (-1 if m.determinant()<0 else 1)
    finally:
        ee.to_mesh_clear()
    if len(tri)==0:
        raise ValueError("No triangles to read the normal map from")
    bvh=BVHTree.FromPolygons(verts,tri.tolist(),all_triangles=True)
    q=[point.dot(ray) for point in verts]
    pad=max((max(q)-min(q))*.06,(u[-1]-u[0])*.002,1e-8)
    front=min(q)-pad
    dist=max(q)-front+pad
    iy,ix=np.where(mask & (fade>0))
    if not len(iy):
        return np.zeros_like(fade),np.zeros_like(fade)
    all_u=[right*float(x) for x in u]
    all_v=[up*float(y)+ray*front for y in v]
    hits=np.empty((len(iy),3),np.float64)
    faces=np.full(len(iy),-1,dtype=np.int64)
    for k,(y,x) in enumerate(zip(iy,ix)):
        at,_,i,_=bvh.ray_cast(all_v[y]+all_u[x],ray,dist)
        if at is not None:
            hits[k]=tuple(at)
            faces[k]=i
    ok=faces>=0
    faces,hits,iy,ix=faces[ok],hits[ok],iy[ok],ix[ok]
    gx=np.zeros_like(fade);gy=np.zeros_like(fade)
    if not len(faces):
        return gx,gy
    a,b,c=np.moveaxis(xyz[tri[faces]],1,0); e=b-a;f=c-a;o=hits-a
    dot=lambda a,b:np.einsum("ij,ij->i",a,b)
    ee,ff,ef,eo,fo=dot(e,e),dot(f,f),dot(e,f),dot(e,o),dot(f,o)
    den=ee*ff-ef**2
    ok=den>np.maximum(ee*ff*1e-12,np.finfo(float).tiny)
    if not ok.any():
        return gx,gy
    wb=(ff[ok]*eo[ok]-ef[ok]*fo[ok])/den[ok]
    wc=(ee[ok]*fo[ok]-ef[ok]*eo[ok])/den[ok]
    weights=np.clip(np.column_stack((1-wb-wc,wb,wc)),0,1)
    weights/=weights.sum(axis=1,keepdims=True)
    corners=loops[faces[ok]]
    interp=lambda vals:(vals[corners]*weights[:,:,None]).sum(axis=1)
    unit=lambda x:x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-9)
    n=unit(interp(nn));t=interp(tt);t=unit(t-n*dot(n,t)[:,None])
    b=np.cross(n,t)*np.where((ss[corners]*weights).sum(axis=1)<0,-1,1)[:,None]
    st=(interp(uv)%1)*np.array((tw,th))-.5
    ij=np.floor(st).astype(np.int64);sx,sy=(st-ij).T;tx,ty=ij.T
    pix=np.empty(tw*th*4,np.float32);im.pixels.foreach_get(pix)
    rgb=pix.reshape(th,tw,4)[:,:,:3]
    c=(rgb[ty%th,tx%tw]*((1-sx)*(1-sy))[:,None]+
       rgb[ty%th,(tx+1)%tw]*(sx*(1-sy))[:,None]+
       rgb[(ty+1)%th,tx%tw]*((1-sx)*sy)[:,None]+
       rgb[(ty+1)%th,(tx+1)%tw]*(sx*sy)[:,None])*2-1
    if flip:
        c[:,1]*=-1
    nm=unit(t*c[:,0,None]+b*c[:,1,None]+n*c[:,2,None])
    out=np.array(-ray)
    confidence=np.clip((np.minimum(n@out,nm@out)-.32)/.42,0,1)
    def slopes(x):
        return -np.column_stack((x@np.array(right),x@np.array(up)))/np.maximum(x@out,.35)[:,None]
    d=np.nan_to_num((slopes(nm)-slopes(n))*confidence[:,None])
    gx[iy[ok],ix[ok]]=d[:,0];gy[iy[ok],ix[ok]]=d[:,1]
    return gx,gy


def reconstruct(raw,mask,source,right,up,ray,u,v,relief_height,cfg):
    """Return normalized heights with the same footprint. X/Y never move."""
    mask=mask>.5
    dx=(u[1]-u[0])*cfg.mm_per_unit;dy=(v[1]-v[0])*cfg.mm_per_unit
    height=relief_height*cfg.mm_per_unit
    if min(dx,dy,height)<=0:
        raise ValueError("Invalid relief or scene scale")
    fade=_silhouette_weight(mask, math.ceil(.60/min(dx,dy)))
    base=raw.copy()
    if cfg.blur_mm>0:
        sx,sy=cfg.blur_mm/dx,cfg.blur_mm/dy
        mean=_gaussian(raw*mask,sx,sy)/np.maximum(_gaussian(mask.astype(np.float32),sx,sy),1e-8)
        base+=fade*(mean-raw)
    if cfg.image is not None and cfg.height_mm>0:
        gx,gy=_tangent_slopes(source,right,up,ray,u,v,mask,fade,cfg.image,cfg.flip_green)
        h,w=raw.shape
        kx,ky=np.meshgrid(2*np.pi*np.fft.fftfreq(w,dx),2*np.pi*np.fft.fftfreq(h,dy))
        if w%2==0: kx[:,w//2]=0
        if h%2==0: ky[h//2,:]=0
        length=max(1.5,5*max(dx,dy))
        detail=np.fft.ifft2(-1j*(
            kx*np.fft.fft2(gx*fade)+ky*np.fft.fft2(gy*fade))/
            (kx*kx+ky*ky+(2*np.pi/length)**2)).real
        detail=_gaussian(detail,.045/dx,.045/dy)
        values=np.abs(detail[fade>.65])
        if not values.size:
            values=np.abs(detail[fade>0])
        scale=np.percentile(values,99) if values.size else 0
        if scale>1e-9:
            base+=((cfg.height_mm/height)*np.tanh(detail/scale*1.5)*fade).astype(np.float32)
    # Keep background and edge pixel values unchanged even for a strong effect.
    return np.where(fade>0,np.clip(base,0,1),raw)
