"""Export the COLMAP poses into Three.js coordinates without touching the source."""
import argparse
import json
from pathlib import Path
import numpy as np
import pycolmap as pc

def export(root, target):
    model = pc.Reconstruction(root / "sparse")
    cameras = []
    for im in sorted(model.images.values(), key=lambda frame: frame.name):
        if not im.has_pose:
            continue
        cam = model.cameras[im.camera_id]
        if cam.model.name != "PINHOLE":
            raise ValueError("Use the undistorted PINHOLE reconstruction in the brush folder.")
        w2c = np.eye(4)
        w2c[:3] = im.cam_from_world().matrix()
        # COLMAP camera coordinates are right/down/forward. Three uses right/up/back.
        c2w = np.linalg.inv(w2c) @ np.diag([1.,-1.,-1.,1.])
        assert np.allclose(c2w[:3,3], im.projection_center())
        assert np.allclose(np.linalg.det(c2w[:3,:3]),1.)
        assert np.allclose(w2c @ c2w, np.diag([1.,-1.,-1.,1.]))
        cameras.append(dict(image=im.name,width=cam.width,height=cam.height,
            intrinsics=dict(zip(['fx','fy','cx','cy'],cam.params.tolist())),
            cameraToWorld=c2w.flatten(order='F').tolist()))
    if not cameras:
        raise ValueError('No registered cameras')
    result=dict(convention="Three.js camera to COLMAP world, column-major. Use Matrix4.fromArray directly.",frames=cameras)
    target.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(f"Saved {len(cameras)} poses to {target}")

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path,nargs='?',default=Path('example/brush'))
    parser.add_argument('target',type=Path,nargs='?',default=Path('madrid-cameras.json'))
    args=parser.parse_args()
    export(args.root,args.target)
