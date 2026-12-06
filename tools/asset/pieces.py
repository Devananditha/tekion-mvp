import sys, trimesh, numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
def split_pieces(m):
    v=np.round(m.vertices,5); _,inv=np.unique(v,axis=0,return_inverse=True); inv=inv.reshape(-1)
    f=inv[m.faces]; e=np.concatenate([f[:,[0,1]],f[:,[1,2]]]); n=int(inv.max())+1
    k,lab=connected_components(coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),shape=(n,n)),directed=False)
    fl=lab[f[:,0]]
    return [np.where(fl==c)[0] for c in np.unique(fl)]
if __name__=="__main__":
    s=trimesh.load('supra_src.glb',force='scene',process=False)
    name=sys.argv[1]
    node=[n for n in s.graph.nodes_geometry if n.startswith(name)][0]
    T,g=s.graph[node]; m=s.geometry[g]; V=trimesh.transform_points(m.vertices,T)
    P=split_pieces(m)
    rows=[]
    for fi in P:
        vi=np.unique(m.faces[fi]); pv=V[vi]; mn,mx=pv.min(0),pv.max(0)
        rows.append((len(fi),(mn+mx)/2,mx-mn))
    rows.sort(key=lambda r:-np.prod(r[2]+1e-3))
    print(node,len(P),"pieces")
    for t,c,sz in rows[:int(sys.argv[2]) if len(sys.argv)>2 else 40]:
        print(f" tris={t:5d} c={np.round(c,2)} size={np.round(sz,3)}")
