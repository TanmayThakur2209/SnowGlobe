"""Local SnowGlobe experiments. Run python snow.py --help."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import urllib.request
import imageio_ffmpeg
import numpy as np

URL = 'https://upload.wikimedia.org/wikipedia/commons/c/c8/Walking_in_MADRID_-_Spain_-_Christmas_Lights_-_4K_60fps_%28UHD%29.webm'
SHA = '8f504f4508c82fb85fa6c0d1fd2223ab0fecba12cc582f4652c5c12abb2f9817'
SIZE = 128000000
RATE = 8000

def fetch():
    video = Path('cache/madrid-prefix.webm')
    video.parent.mkdir(exist_ok=True)
    if not video.exists():
        print('Fetching the first 128 MB of the Madrid walk from Wikimedia Commons...')
        request = urllib.request.Request(URL, headers={'Range':f'bytes=0-{SIZE-1}',
            'User-Agent':'SnowGlobe/0.1 (local reconstruction example, Python urllib)'})
        with urllib.request.urlopen(request, timeout=90) as stream:
            data = stream.read(SIZE)
        if hashlib.sha256(data).hexdigest() != SHA:
            raise RuntimeError('Original file changed or incomplete. Use the included example.')
        video.write_bytes(data)
    elif hashlib.sha256(video.read_bytes()).hexdigest() != SHA:
        raise RuntimeError('Cached video is incomplete. Rename it before retrying.')
    return video

def ffmpeg(file, start, duration, *args):
    result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin','-v','error',
        '-ss',str(start),'-i',str(Path(file).resolve(strict=True)),'-t',str(duration),*args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout

def audio(path, start=0, length=60):
    samples = ffmpeg(path,start,length,'-vn','-ac','1','-ar',str(RATE),'-f','f32le','-')
    return np.frombuffer(samples,dtype='<f4').astype(float)

def offset(a,b):
    """Positive offset means the second clip started later on the common timeline."""
    if min(len(a),len(b)) < RATE*3 or min(np.std(a),np.std(b)) < 1e-5:
        return {'status':'too short or silent'}
    a,b = np.diff(a),np.diff(b)
    n = 1 << (len(a)+len(b)-2).bit_length()
    corr = np.fft.irfft(np.fft.rfft(a,n)*np.fft.rfft(b[::-1],n),n)[:len(a)+len(b)-1]
    k = np.arange(len(corr)) - len(b)+1
    left = np.maximum(0,k)
    right = np.minimum(len(a),len(b)+k)
    def energy(x,i,j):
        p = np.r_[0,np.cumsum(x*x)]
        return np.maximum(0,p[j]-p[i])
    norm = np.sqrt(energy(a,left,right)*energy(b,left-k,right-k))
    scores = np.where(right-left >= max(2*RATE, min(len(a),len(b))//4),
                      np.abs(corr)/np.maximum(norm,1e-9),0.)
    best = np.argmax(scores)
    peak = float(scores[best])
    rival = scores[np.abs(k-k[best]) > RATE//10].max(initial=0)
    good = peak > .08 and peak > 1.35*rival
    return dict(status='aligned' if good else 'uncertain',
                offset_seconds=float(k[best]/RATE) if good else None,
                peak=round(peak,4),runner_up=round(float(rival),4))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    sub.add_parser('demo', help='Download a limited source segment, run sync control and reconstruct Madrid')
    sync = sub.add_parser('sync', help='Compare audio in the first minute against the first file')
    sync.add_argument('videos',nargs='+')
    process = sub.add_parser('scene',help='Use short clips with shared static landmarks')
    process.add_argument('videos',nargs='+')
    process.add_argument('--start',type=float,default=0)
    process.add_argument('--seconds',type=float,default=17)
    for cmd in (process, sub.choices['demo']):
        cmd.add_argument('--out',type=Path,default=Path('runs/first'))
    flags = parser.parse_args()
    if flags.mode=='sync':
        if len(flags.videos)<2:
            parser.error('Give at least two files')
        first = audio(flags.videos[0])
        print(json.dumps({v:offset(first,audio(v)) for v in flags.videos[1:]}, indent=2))
        return
    out = flags.out.resolve()
    if out.exists():
        parser.error('Output already exists. Choose a new directory with --out.')
    if flags.mode=='demo':
        videos,start,duration = [fetch()],62,17
        test = offset(audio(videos[0],62,12),audio(videos[0],64.75,12))
        print('Single-source control. Expected +2.75 s.',test,flush=True)
    else:
        videos,start,duration = flags.videos,flags.start,flags.seconds
    if start<0 or not 0<duration<=30 or len(videos)>4:
        parser.error('Use up to four clips, nonnegative start and 0 < seconds <= 30.')
    out.mkdir(parents=True)
    if flags.mode=='demo':
        (out/'control.json').write_text(json.dumps(test,indent=2))
    for i,path in enumerate(videos):
        dest=out/'frames'
        if len(videos)>1:
            dest=dest/f'camera{i}'
        dest.mkdir(parents=True)
        ffmpeg(path,start,duration,'-an','-vf','fps=3,scale=960:-2','-q:v','2',str(dest/'%05d.jpg'))
        if len(list(dest.glob('*.jpg')))<10:
            raise ValueError('Fewer than 10 frames. Check clip length and start time.')
    from geometry import reconstruct
    scene=reconstruct(out)
    from preview import export
    export(scene,out,flags.mode=='demo')
    print('Open',out/'preview.html')
    print('Train in Brush using',out/'brush')

if __name__=='__main__':
    main()
