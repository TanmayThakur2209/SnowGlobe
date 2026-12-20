"""Register an existing Brush export trained on example/brush for local presentation."""
import argparse
import json
import shutil
import uuid
from pathlib import Path

from backend import coverage,jobs,media
from snow import ffmpeg

def install(ply,video):
    with ply.open('rb') as stream:
        header=stream.read(65536).split(b'end_header')[0]
        if not all(field in header for field in (b'rot_0',b'scale_0',b'f_dc_0')):
            raise ValueError('Expected a trained Gaussian PLY')
    path=json.loads(Path('madrid-cameras.json').read_text())
    items=[dict(id='walk',kind='video',offset_seconds=0,status='reference',file='walk.mp4',
                name='Madrid Christmas walk',author='POPtravel',duration=17,selected=len(path['frames']))]
    index={}
    for j,f in enumerate(path['frames']):
        index[f['image']]=dict(source='walk',time=j/3,local=j/3)
        f.update(index[f['image']])
    metrics=coverage.analyze(coverage.pc.Reconstruction(Path('example/brush/sparse')),index,items)
    mid=uuid.uuid4().hex
    root=jobs.memory_dir(mid)
    (root/'videos').mkdir(parents=True)
    ffmpeg(video,62,17,'-vf','fps=24,scale=960:-2','-an','-c:v','libx264','-preset','fast','-crf','18',str(root/'videos/walk.mp4'))
    items[0].update(media.inspect(root/'videos/walk.mp4'))
    path.update(items=items,coverage=metrics)
    (root/'cameras.json').write_text(json.dumps(path))
    shutil.copyfile('example/brush/images/00001.jpg',root/'cover.jpg')
    shutil.copyfile(ply,root/'scene.ply')
    with jobs.connect() as db:
        db.execute("""INSERT INTO memories(id,name,quality,status,stage,message,created_at,updated_at,
            items,video_count,scene_file,camera_file,credits,metrics,description)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mid,'Madrid in December','preview','completed','ready','Imported Brush scene',jobs.now(),
             jobs.now(),json.dumps(items),1,str(root/'scene.ply'),str(root/'cameras.json'),'POPtravel',
             json.dumps({k:v for k,v in metrics.items() if k!='cells'}),'Imported Madrid demo. Silent comparison clip.'))
    print(mid)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ply',type=Path)
    parser.add_argument('--video',type=Path,default=Path('cache/madrid-prefix.webm'))
    args=parser.parse_args()
    install(args.ply,args.video)
