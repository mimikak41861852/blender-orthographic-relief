"""Periodic cubic B-spline approximation and local grid deformation."""
import numpy as np


def curve(p, passes):
    # Cyclic binomial low-pass controls. Sample the uniform cubic B-spline
    # at the knots (basis weights 1/6, 4/6, 1/6); never interpolate corners.
    for _ in range(passes):
        p = (np.roll(p,1,0)+2*p+np.roll(p,-1,0))/4
    return (np.roll(p,1,0)+4*p+np.roll(p,-1,0))/6


def cross(u,v):
    return u[...,0]*v[...,1]-u[...,1]*v[...,0]


def check_boundary(points, edges):
    # Compare non-neighbours with overlapping bounding boxes, across all loops.
    cells = {}
    for i,j in edges:
        a,b = points[i],points[j]
        region = np.floor(np.array([np.minimum(a,b)-1e-5,np.maximum(a,b)+1e-5])).astype(int)
        for x in range(region[0,0],region[1,0]+1):
            for y in range(region[0,1],region[1,1]+1):
                bucket = cells.setdefault((x,y),[])
                for k,l in bucket:
                    if i==l or j==k:
                        continue
                    c,d = points[k],points[l]
                    if np.any(np.maximum(a,b)+1e-5<np.minimum(c,d)) or np.any(np.maximum(c,d)+1e-5<np.minimum(a,b)):
                        continue
                    if (cross(b-a,c-a)*cross(b-a,d-a)<=1e-9 and
                        cross(d-c,a-c)*cross(d-c,b-c)<=1e-9):
                        raise ValueError("Spline contours touch. Increase resolution or turn off Spline Outline.")
                bucket.append((i,j))


def fit(v, faces, n, count, right, up, pitch, offset=0.0):
    walls = faces[2*count:]
    nxt = {a:b for b,a,_,_ in walls}
    if len(nxt)!=len(walls) or set(nxt)!=set(nxt.values()):
        raise ValueError("Point-touching silhouette. Increase resolution or disable Spline Outline.")
    basis = np.array([tuple(right),tuple(up)])
    xy = np.asarray(v[n:]) @ basis.T / pitch
    boundary = np.array(list(nxt))
    loops = []
    todo = set(nxt)
    while todo:
        a = next(iter(todo))
        ids = []
        while a in todo:
            todo.remove(a)
            ids.append(a)
            a = nxt[a]
        loops.append(np.array(ids))
    # Only diffuse over the first four rows of cells, keeping all heights.
    grid = np.asarray(faces[:count],dtype=np.int32)
    band = np.zeros(n,bool)
    band[boundary] = True
    for _ in range(4):
        band[grid[band[grid].any(axis=1)]] = True
    rows = np.flatnonzero(band[grid].any(axis=1))
    q = grid[rows]
    a,b = q.ravel(),np.roll(q,-1,1).ravel()
    a,b = np.r_[a,b],np.r_[b,a]
    band[boundary] = False
    free = np.flatnonzero(band)
    degree = np.bincount(a,minlength=n)[free,None]
    d = np.zeros_like(xy)
    for ids in loops:
        p = xy[ids]
        for passes in (14,10,6,3,1,0):
            delta = curve(p,passes)-p
            if np.max(np.linalg.norm(delta,axis=1))<=1.75 and np.max(np.linalg.norm(delta,axis=1)) < .35*np.linalg.norm(np.ptp(p,axis=0)):
                break
        else:
            raise ValueError("Spline tolerance exceeded. Increase resolution.")
        d[ids] = delta
    if offset:
        check_boundary(xy+d,nxt.items())
        expand(xy, d, loops, offset / pitch)
    for _ in range(12):
        total = np.zeros_like(d)
        np.add.at(total,a,d[b])
        d[free] = total[free]/degree
    points = xy+d
    check_boundary(points,nxt.items())
    corners = points[q]
    turns = cross(np.roll(corners,-1,1)-corners,np.roll(corners,1,1)-corners)
    # Concave cells need the interior diagonal on both caps.
    quality = np.minimum(turns[:,:2],turns[:,2:])
    if np.min(quality.max(axis=1))<.001:
        raise ValueError("Spline would fold a cell. Increase resolution or turn off Spline Outline.")
    splits = {}
    for r in np.flatnonzero(turns.min(axis=1)<.005):
        i = int(rows[r])
        u,w,x,y = map(int,np.roll(q[r],1-int(quality[r].argmax())))
        pair = ((u,w,x),(u,x,y))
        splits[i] = pair
        splits[i+count] = tuple(tuple(j+n for j in reversed(t)) for t in pair)
    for i in np.flatnonzero(np.any(d,axis=1)):
        shift = d[i] @ basis * pitch
        for j in (i,i+n):
            v[j] = tuple(np.asarray(v[j])+shift)
    return splits


def expand(xy, d, loops, distance):
    """Intersect consecutive shifted support lines in the projection plane."""
    from mathutils.bvhtree import BVHTree
    error = "Offset closes a gap or folds an edge. Reduce Outline Offset (mm)."
    strips, vertices = [], []
    for ids in loops:
        p = xy[ids]+d[ids]
        edge = np.roll(p,-1,0)-p
        length = np.linalg.norm(edge,axis=1)
        if np.min(length)<1e-5:
            raise ValueError(error)
        normals = np.column_stack((edge[:,1],-edge[:,0]))/length[:,None]
        m = normals + np.roll(normals,1,0)
        denom = (m*normals).sum(1)
        if denom.min() < .1:
            raise ValueError(error)
        move = m*(distance/denom[:,None])
        target = p+move
        new_edge = np.roll(target,-1,0)-target
        if np.min((edge*new_edge).sum(1)/length)<1e-4:
            raise ValueError(error)
        # The union of the swept trapezoids includes intermediate offsets.
        start = len(vertices)
        size = len(ids)
        vertices.extend((float(x),float(y),0.) for x,y in np.vstack((p,target)))
        for k in range(size):
            a,b = start+k,start+(k+1)%size
            strips.append((a,b,b+size,a+size))
        d[ids] += move
    tree = BVHTree.FromPolygons(vertices,strips,epsilon=1e-5)
    for a,b in tree.overlap(tree):
        if set(strips[a]).isdisjoint(strips[b]):
            raise ValueError(error)
