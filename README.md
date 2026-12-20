# SnowGlobe

**Don't just watch your memories. Step inside them.**

Collect a celebration from several perspectives. Match shared audio, reconstruct a static scene from overlapping views, then follow the recorded paths or explore on your own. The coverage map shows where another angle would help.

## Start on Windows

Use Python 3.12, Node 22.12+ or a compatible newer release, FFmpeg with ffprobe on PATH, WebGL 2 and [Brush](https://github.com/ArthurBrussee/brush/releases). Tested with brush-cli 0.3.0. Select the high-performance NVIDIA GPU for brush_app.exe in Windows Graphics settings. This workspace already has the dependencies and build. For a new checkout run once from the root.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm --prefix web ci
npm --prefix web run build
~~~

Start each command in its own PowerShell terminal at the project root. Launch the organizer first.

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
~~~

~~~powershell
npm --prefix web run dev
~~~

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:guest --host 127.0.0.1 --port 8001
~~~

Open [SnowGlobe](http://127.0.0.1:5173/). The guest service is needed only for invitation links. Rebuild web after edits for guests. Brush discovery checks BRUSH_EXE, PATH and the extracted Windows Downloads folder. Override it before starting the organizer if necessary.

~~~powershell
$env:BRUSH_EXE = "$env:USERPROFILE\Downloads\brush-app-x86_64-pc-windows-msvc\brush_app.exe"
~~~

## Make a memory

1. Choose Create a Memory. Enter the occasion and date. Drop one or more videos, stills or a mix. The upload begins on selection. Invite others via the expiring contribution link or QR. Default links work only on this PC. See [guest networking and S3](AWS_SETUP.md) for phones.
2. Use a moving shot with steady overlap and fixed landmarks. For photos try 15-30 overlapping pictures. Accepted formats include MP4, MOV, WebM, MKV, AVI, M4V, 3GP, MTS, JPEG, PNG, WebP and HEIC/HEIF if decodable. A browser may lack playback support even if FFmpeg can decode a file.
3. Check audio sync. Correct the start offset manually if needed. Set the event interval to at most 30 seconds. At least eight distinct views are required. The local workflow accepts up to 100 files, 4 GiB per file and 180 selected frames. Keep some free disk space for each revision.
4. Choose Preview (500 steps, 640 px), Balanced (6,000, 960 px) or High (20,000, 1280 px). The worker runs one job at a time. Numerical progress appears only when measured. Stay on the page for automatic viewing, or reopen through My Memories. A failed attempt can be retried. Cancel stops a job. Delete removes the memory and its files.
5. Use the perspective menu, Original, timeline and Coverage. Space plays or pauses, arrows seek, F toggles exploration and R resets a recorded view. Drag or pinch to orbit and zoom. WASD and Q/E move in free mode. Photo tours are spatial. Add footage through Share & add and reconstruct to compare model summaries. Viewing links include originals and contributor names.
6. [Open PLY](http://127.0.0.1:5173/viewer) reads a trained file locally. Only enable the Madrid path for the matching example. A sparse point cloud cannot substitute for trained Gaussians.

The app uses backend/data for local SQLite and isolated memory directories. No credentials are needed locally. Get API details at [FastAPI docs](http://127.0.0.1:8000/docs). Read [architecture](ARCHITECTURE.md), [verification and limitations](#verification), [demo script](DEMO_GUIDE.md) and [submission draft](SUBMISSION.md).

## Follow a reconstruction

Open the memory through My Memories â†’ Manage & share. Expand **Up next** to see all eight stages. The organizer terminal prints an update every five seconds. Percentages measure the current operation only. Camera registration can finish with fewer poses than selected views.

Windows uses pywinpty to read Brush's terminal bar. Training time remaining uses recent measured steps after at least three samples spanning four seconds. It excludes export and disappears after 12 seconds without new samples. If the tool reports no counters, the panel keeps showing elapsed time and the current operation. Restart the organizer after upgrading, once any existing job finishes.

## Optional Madrid demonstration

Media, generated camera files and models are excluded from Git. Explore Demo appears only when a credited local demo exists. On a fresh checkout, initialize the organizer and run the first two commands below. The first downloads and hash-checks 128 MB and reconstructs the Madrid clip. Train that exact example/brush dataset in Brush, then run the third command with your export path. The importer copies the model and makes a silent comparison clip. Restart Vite to enable the optional manual Madrid path. Skip generation if the matching files already exist.

~~~powershell
.\.venv\Scripts\python.exe snow.py demo --out example
.\.venv\Scripts\python.exe export_cameras.py
.\.venv\Scripts\python.exe import_demo.py "$env:USERPROFILE\Downloads\brush-app-x86_64-pc-windows-msvc\export_20000.ply"
~~~

The original offline sparse inspector remains available in example/preview.html. Its baseline was 51 registered frames, 7,826 points and 0.413 px mean reprojection error. The +2.75 s audio control used excerpts of one recording.

## Verification

The current live AWS endpoint is still the earlier guest-only deployment; the Batch GPU migration in `infra/template.yaml` is prepared locally and has not been deployed. See [AWS setup and teardown](AWS_SETUP.md) before changing it. GPU processing requires at least 8 On-Demand G/VT vCPUs in ap-south-1; the verified quota is currently zero. No GPU was launched.

For a browser-based AWS editing workspace, use [CloudShell setup](CLOUD_DEV.md). CloudShell stores source code in its persistent home directory; reconstruction is designed to run in AWS Batch, not in the IDE.

Run the browser smoke check after the production build with Chrome installed. It intercepts requests in memory and does not contact AWS.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m unittest -v
npm --prefix web run typecheck
npm --prefix web run build
.\.venv\Scripts\python.exe infra/stage.py
.\.venv\Scripts\cfn-lint.exe infra/template.yaml
.\.venv\Scripts\python.exe -m infra.smoke
~~~

### Local reconstruction comparison

On the RTX 4050, the same 44 registered views produced 2,204 Gaussians at 500 steps and 8,611 at 6,000. Training took 7.71 s and 152.06 s respectively. The latter includes deliberate cooling pauses and export. Mean Chrome screenshot PSNR against three undistorted training views increased from 18.00 to 20.88 dB. This measures reproduction at known poses only. The study shows a laptop playing a performance. It does not reconstruct the venue. The footage and derivatives stay private.

## Attribution

Source video by POPtravel, [Walking in MADRID - Spain - Christmas Lights - 4K 60fps (UHD)](https://commons.wikimedia.org/wiki/File:Walking_in_MADRID_-_Spain_-_Christmas_Lights_-_4K_60fps_(UHD).webm), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). This example extracts and resizes frames, estimates camera geometry, undistorts images and visualizes derived points, makes cropped comparison clips and trains Gaussian scenes. Original audio is not bundled. Keep the author, source, licence and modifications in demo credits if reused.

Tools include [COLMAP / PyCOLMAP](https://github.com/colmap/colmap), [NumPy](https://numpy.org), [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) and [FFmpeg](https://ffmpeg.org). The source was developed with OpenAI ChatGPT / Codex assistance. Disclose the tools used in your hackathon write-up. The example and generated files are ignored by Git. Keep credits in the public repository.


## Independent recordings for future tests

Neither dataset was used in the benchmarks. Check audio overlap and reuse rights before downloading or including clips in a competition entry.

- [MMIP](https://mmip.cs.ucy.ac.cy/) offers simultaneous multi-angle instrumental performances. Its [CC BY-NC-SA 4.0 terms](https://mmip.cs.ucy.ac.cy/License.html) call for credit to MMIP, University of Cyprus and CYENS Centre of Excellence. Cite the [authors and paper](https://doi.org/10.1111/cgf.70025), indicate changes and share adaptations alike for noncommercial use.
- [SKY-Piano](https://joonhyungbae.github.io/skypiano/) has multiview performance video, audio and MIDI. Access requires permission. Respect the research conditions and CC BY-NC-ND 4.0 restrictions. Do not distribute adapted scenes without separate permission.

## Train a first Gaussian scene on Windows

1. Extract the entire ZIP. Get the Windows desktop version of [Brush](https://github.com/ArthurBrussee/brush/releases) from its official releases. Plug in the laptop and select the NVIDIA high performance GPU for Brush in Windows graphics settings if needed.
2. Open the **example/brush** directory as a training dataset in Brush. It contains undistorted images and a COLMAP sparse model. If your build wants a ZIP, compress the images and sparse directories together at the archive root.
3. Start at the supplied 960 pixel width or below. Watch the training preview, then inspect a small move beside the original path. If memory runs low, try a 640 pixel maximum image size and reduce the Gaussian count limit if available. Export the trained scene as a Gaussian PLY for the web viewer.
4. Inspect signs, lights and people for ghosting. The street was filmed facing forward, so stay near the recorded path. A full orbit around an unseen object cannot be recovered from this shot. The generated sparse_points.ply contains only sparse points.

No AWS account, WSL or CUDA toolkit is needed to use the browser viewer. The local reconstruction backend needs Python and Brush; training uses the selected compatible NVIDIA graphics device.

## Reproduce from the original video

Use 64-bit Python 3.12 or 3.13 on Windows. Run in PowerShell from this folder. The virtual environment keeps dependencies separate.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe snow.py demo --out runs\madrid
Start-Process .\runs\madrid\preview.html
```

The demo fetches the first 128 MB of the original from Wikimedia, checks its hash, samples 62â€“79 seconds at 3 fps and uses CPU PyCOLMAP. The cache is a partial video. Keep the supplied example if the source changes. For a rerun use a fresh output name. The output can vary slightly between runs.

## Test other licensed footage

```powershell
.\.venv\Scripts\python.exe snow.py sync .\camA.mp4 .\camB.mp4
.\.venv\Scripts\python.exe snow.py scene .\camA.mp4 .\camB.mp4 --seconds 10 --out runs\pair
```

Sync estimates each recording's start against the first track using up to 60 seconds of audio. A positive value means a later start. Inspect uncertain estimates manually. It assumes shared audio, a single constant offset and meaningful overlap. It cannot correct clock drift or independent edits. The scene command uses static background matches independently of the audio offsets. It accepts one to four local inputs with a common start argument and up to 30 seconds each. Multi-input exhaustive matching can be slow. Check geometry.json for frame names from each camera before claiming a combined result. Separate models can form and only the largest is exported. A missing camera is a failed merge.

### Preview cloud sign-in on Windows

From the repository root, run `npm.cmd --prefix web run dev -- --mode cloud --port 5174` and open `http://127.0.0.1:5174/signin`. This preview uses the deployed Cognito configuration and proxies API requests to the cloud; use the deployed HTTPS site for S3 uploads. Normal `npm.cmd --prefix web run dev` keeps the original local backend workflow.

## Vercel deployment

The public frontend is deployed at https://snowglobereality.vercel.app. Vercel serves the Vite frontend and routes `/api/*` to the SnowGlobe API Gateway in ap-south-1. Uploads remain in private S3. Vercel Git integration is connected to the repository main branch. The Hobby tier is free for personal, non-commercial projects, subject to its usage limits. `.com` domains require separate registration.
