"""Draft the pedestal only. Reject changes to the topology of its offset."""
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def draft(v, f, n, count, shape, normal, thickness, angle):
    distance = thickness * math.tan(math.radians(angle))
    error = "Base draft would close a gap, fold a wall or lose precision. Reduce angle/thickness or use Rectangle."
    if not 0 < angle <= 45:
        raise ValueError("Base Draft Angle must be 0 to 45 degrees")

    def add(point):
        v.append(tuple(point))
        return len(v) - 1

    if shape == 'RECTANGLE':
        # Split the original planar side at the datum. A relief may
        # meet the datum at any number of samples along this edge.
        # Use original perimeter samples for both caps.
        edges = []
        for side in f[count+1:]:
            chain = list(reversed(side[2:]))
            edges.extend(zip(chain, chain[1:]))
        del v[n:]
        del f[count+1:]
        back = {a:add(Vector(v[a])-normal*(Vector(v[a]).dot(normal)+thickness))
                for a,b in edges}
        f[count] = tuple(reversed(list(back.values())))
    else:
        edges = [(a,b) for b,a,_,_ in f[2*count:]]
        del f[2*count:]
        back = {a:a+n for a,b in edges}

    if len(back) != len(edges) or set(back) != {b for a,b in edges}:
        raise ValueError("Point-touching silhouette. Change resolution or use Rectangle.")
    out = {}
    prev = {}
    for a,b in edges:
        delta = Vector(v[back[b]]) - Vector(v[back[a]])
        out[a] = delta.normalized().cross(normal)
        prev[b] = a
    rim, foot = {}, {}
    for a in back:
        p = Vector(v[back[a]])
        top = Vector(v[a])
        h = top.dot(normal)
        rim[a] = a if h <= 0 else add(p + normal*thickness)
        # Intersection of adjacent offset lines, including straight runs.
        m = out[prev[a]] + out[a]
        if m.dot(out[a]) < .5:
            raise ValueError(error)
        foot[a] = add(p + m*(distance/m.dot(out[a])))

    strips = []
    for a,b in edges:
        x,y = back[a],back[b]
        i,j = foot[a],foot[b]
        u,w = rim[a],rim[b]
        if (Vector(v[j])-Vector(v[i])).dot(Vector(v[y])-Vector(v[x])) <= 0:
            raise ValueError(error)
        for k,l in ((i,x),(j,y)):
            if abs((Vector(v[k])-Vector(v[l])).dot(out[a])-distance) > distance*.001:
                raise ValueError(error)
        upper = tuple(dict.fromkeys((b,a,u,w)))
        if len(upper) >= 3:
            f.append(upper)
        f.append((w,u,i,j))
        strips.append((x,y,j,i))
    # The back apron covers the entire sweep of the offset. Non-neighbour
    # strips must be disjoint, even when the final contours look valid.
    if shape != 'RECTANGLE':
        ids = {k for face in strips for k in face}
        index = {k:i for i,k in enumerate(ids)}
        tree = BVHTree.FromPolygons([v[k] for k in ids],
            [tuple(index[k] for k in face) for face in strips],
            epsilon=distance*1e-5)
        for i,j in tree.overlap(tree):
            if set(strips[i]).isdisjoint(strips[j]):
                raise ValueError(error)
    f.extend(strips)


def smooth_boundary(v, faces, n, count, normal, pitch):
    walls = faces[count*2:]
    nxt = {a:b for b,a,_,_ in walls}
    prev = {b:a for a,b,_,_ in walls}
    if len(nxt) != len(walls) or nxt.keys() != prev.keys():
        raise ValueError("Point-touching silhouette. Change resolution or use Rectangle.")
    start = {a:Vector(v[n+a]) for a in nxt}
    points = start
    for _ in range(5):
        points = {a:(points[prev[a]]+2*p+points[nxt[a]])*.25
                  for a,p in points.items()}
    # Disjoint vertex neighbourhoods and positive projected face Jacobians
    # preserve the grid embedding. Both caps get the same planar displacement.
    affected = [face for face in faces[:count] if any(i in nxt for i in face)]
    for a,p in points.items():
        d = p-start[a]
        d -= normal*d.dot(normal)
        if d.length > .48*pitch:
            d = d.normalized()*(.48*pitch)
        for i in (a,n+a):
            v[i] = tuple(Vector(v[i])+d)
    for face in affected:
        q = [Vector(v[i+n]) for i in face]
        for i,p in enumerate(q):
            if (q[(i+1)%4]-p).cross(q[i-1]-p).dot(normal) < pitch*pitch*.001:
                raise ValueError("Outline smoothing folds a cell. Change resolution or disable Smooth Silhouette.")
