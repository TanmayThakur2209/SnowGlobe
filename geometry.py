"""Small CPU reconstruction. Keep the GPU free for Brush."""
import json
from pathlib import Path
import pycolmap as pc

def reconstruct(folder, on_stage=None, focal=None):
    root = Path(folder).resolve()
    images = root / 'frames'
    db = root / 'tracking.db'
    models = root / 'models'
    models.mkdir()
    extract = pc.FeatureExtractionOptions()
    extract.num_threads = 4
    extract.sift.max_num_features = 3000
    if on_stage:
        on_stage('feature_matching', 'Extracting local image features on CPU…')
    pc.extract_features(db, images, camera_mode=pc.CameraMode.PER_FOLDER,
        reader_options=pc.ImageReaderOptions(default_focal_length_factor=0.59), extraction_options=extract, device=pc.Device.cpu)
    if focal:
        with pc.Database.open(db) as database:
            for image in database.read_all_images():
                mm = focal.get(image.name.split('/')[0])
                if mm:
                    cam = database.read_camera(image.camera_id)
                    cam.params[0] = mm * max(cam.width, cam.height) / 36
                    cam.has_prior_focal_length = True
                    database.update_camera(cam)
    match = pc.FeatureMatchingOptions()
    match.num_threads = 4
    params = dict(matching_options=match, device=pc.Device.cpu)
    if on_stage:
        on_stage('feature_matching', 'Matching overlapping image features on CPU…')
    if len(list(images.iterdir()))>1 and any(f.is_dir() for f in images.iterdir()):
        pc.match_exhaustive(db, **params)
    else:
        pairs = pc.SequentialPairingOptions()
        pairs.overlap = 7
        pairs.quadratic_overlap = False
        pc.match_sequential(db, pairing_options=pairs, **params)
    opts = pc.IncrementalPipelineOptions()
    opts.num_threads = 4
    opts.mapper.init_max_forward_motion = 0.9999
    opts.mapper.init_min_tri_angle = 5
    if on_stage:
        on_stage('camera_reconstruction', 'Estimating camera poses and sparse geometry on CPU…')
    scenes = pc.incremental_mapping(db, images, models, options=opts)
    groups = {str(k): sorted(im.name for im in m.images.values() if im.has_pose)
              for k,m in scenes.items()}
    (root/'groups.json').write_text(json.dumps(groups))
    if not scenes:
        raise RuntimeError('No connected scene. Choose a steady moving shot with overlap and fixed landmarks.')
    key = max(scenes, key=lambda k: scenes[k].num_reg_images())
    scene = scenes[key]
    if scene.num_reg_images() < 8:
        raise RuntimeError("Unstable camera solution. Try a different segment with more still landmarks.")
    scene.export_PLY(root / 'sparse_points.ply')
    pc.undistort_images(root / 'brush', models / str(key), images, num_threads=4)
    poses = [{'frame': im.name, 'center': im.projection_center().tolist()}
             for im in sorted(scene.images.values(), key=lambda v:v.name) if im.has_pose]
    report = dict(input_frames=len(list(images.rglob('*.jpg'))),
                  registered=scene.num_reg_images(), points=scene.num_points3D(),
                  mean_reprojection_error_px=round(scene.compute_mean_reprojection_error(),3),
                  models=len(scenes), selected_model=int(key))
    (root / 'geometry.json').write_text(json.dumps(dict(**report,poses=poses), indent=2))
    print(report)
    return scene
