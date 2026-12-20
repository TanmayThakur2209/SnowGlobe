"""Write an offline preview with embedded frame thumbnails, camera poses and sparse points."""
import base64
import json
from pathlib import Path
import numpy as np

def export(scene, out, madrid=False):
    root=Path(out)
    report=json.loads((root/'geometry.json').read_text())
    points=list(scene.points3D.values())
    frames=sorted((i for i in scene.images.values() if i.has_pose),key=lambda i:i.name)
    rot=frames[0].cam_from_world().rotation.matrix()
    xyz=np.array([p.xyz for p in points]) @ rot.T
    center=np.median(xyz,axis=0)
    scale=np.percentile(np.linalg.norm(xyz-center,axis=1),88)
    xyz=(xyz-center)/scale
    data=dict(madrid=madrid, n=report['input_frames'], error=report['mean_reprojection_error_px'],
        points=[[*v.round(5).tolist(),*p.color.tolist()] for v,p in zip(xyz,points)],
        frames=[dict(pos=((rot@im.projection_center()-center)/scale).round(5).tolist(),
                     rot=(im.cam_from_world().rotation.matrix()@rot.T).round(6).flatten().tolist(),
                     file=im.name,
                     img=base64.b64encode((root/'frames'/im.name).read_bytes()).decode())
                for im in frames])
    template=Path(__file__).with_name('viewer.html').read_text(encoding='utf8')
    (root/'preview.html').write_text(template.replace('/*SCENE*/null',json.dumps(data,separators=(',',':'))),encoding='utf8')
