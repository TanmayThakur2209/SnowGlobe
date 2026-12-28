# SnowGlobe

> Don't just watch your memories. Step inside them.

SnowGlobe turns videos and photographs captured at a celebration into an interactive 3D memory. Organizers collect contributions through a shared link or QR code, align recordings using their audio, and reconstruct the scene with computer vision and GPU-accelerated 3D Gaussian Splatting.

Built by Tanmay Thakur for AWS Winter Hacks.

Live frontend: [snowglobereality.vercel.app](https://snowglobereality.vercel.app/). The hosted application accepts media and supports account creation with email verification. AWS GPU reconstruction is currently disabled; uploading media does not start a reconstruction job. The local reconstruction pipeline can use a compatible GPU and Brush.

## The idea

A wedding, concert or birthday can generate dozens of recordings from different phones. Each captures a different angle, starts at a different time and lives on a different device. SnowGlobe brings those contributions into one memory so people can explore the reconstructed environment and revisit synchronized recordings from multiple perspectives.

## What you can do

- Create a memory and upload videos or photographs.
- Invite guests through a shareable link or QR code.
- Align overlapping video recordings using matching audio.
- Choose a reconstruction quality of Preview (500 steps), Balanced (6,000 steps) or High (20,000 steps).
- Explore the Gaussian scene in a browser, switch synchronized recordings and scrub the event timeline.
- Inspect camera coverage and add contributions for reprocessing.
- Import a trained Gaussian PLY directly into the viewer.

## How reconstruction works

1. Media intake collects videos and photos associated with a memory. Guests use an invitation to contribute.
2. Audio alignment compares overlapping recordings to estimate relative start offsets. Photographs do not carry an audio timeline.
3. FFmpeg extracts frames from videos. The reconstruction pipeline uses the frames and suitable photographs as image observations.
4. PyCOLMAP matches features across images, estimates camera poses and reconstructs sparse scene geometry.
5. Brush trains a 3D Gaussian Splatting representation on a compatible GPU and exports the scene as a Gaussian PLY.
6. The browser loads the scene with Three.js and Spark. The viewer supports virtual camera movement alongside playback of the original synchronized recordings.

A Gaussian PLY represents a static scene. The original videos preserve movement and sound. A rendered fly-through can move a virtual camera through the static scene, but it cannot recover unrecorded motion.

## Architecture

The system separates media collection, reconstruction and browser playback. The diagram shows the complete system design. The frontend is hosted on Vercel, and the organizer and guest APIs are deployed on AWS. The GPU worker configuration is prepared for AWS Batch and awaits the required GPU quota and authorization.

```mermaid
flowchart TB
  subgraph Client
    O[Organizer browser]
    G[Guest smartphone]
    V[Three.js and Spark viewer]
  end
  subgraph Cloud
    C[Amazon Cognito]
    A[Amazon API Gateway]
    L[AWS Lambda]
    D[(DynamoDB)]
    S[(Private Amazon S3)]
    Q[Amazon SQS]
    J[Job dispatch]
    B[AWS Batch GPU worker]
  end
  O -. Organizer sign-in .-> C
  O --> A
  G --> A
  C -. Token validation .-> A
  A --> L
  L --> D
  L --> S
  L --> Q
  O -->|Presigned upload| S
  G -->|Presigned upload| S
  Q -. Cloud dispatch design .-> J
  J -. Submit job .-> B
  S -. Read input media .-> B
  B -. Write scene assets .-> S
  S -. Authorized scene access .-> V
  subgraph Local
    F[FastAPI application] --> R[Local reconstruction pipeline]
  end
  R --> V
```

API Gateway routes organizer and guest requests to Lambda. Cognito handles organizer identity, DynamoDB stores application state, S3 holds private assets and SQS handles contribution intake. The optional Batch configuration is prepared but GPU execution is disabled. Dashed cloud reconstruction paths describe the intended deployment; a complete cloud GPU job has not been verified.

### Components

| Component | Responsibility | State |
| --- | --- | --- |
| React, TypeScript, Vite | Memory management and browser interface | Local application and Vercel frontend deployed |
| Three.js, Spark | Gaussian scene rendering and camera controls | Verified locally |
| FastAPI | Local application API and reconstruction orchestration | Verified locally |
| FFmpeg | Media decoding and frame extraction | Verified locally |
| PyCOLMAP | Feature matching, camera pose estimation and sparse geometry | Verified locally |
| Brush | GPU Gaussian training and PLY export | Verified on RTX 4050 |
| API Gateway, Lambda | Organizer and guest APIs | Deployed |
| Amazon S3 | Private media storage and controlled access | Deployed |
| Amazon DynamoDB | Memory and invitation state | Deployed |
| Amazon SQS, AWS Batch | Contribution intake and GPU reconstruction jobs | SQS deployed; Batch GPU execution disabled |
| Amazon Cognito | Organizer authentication | Deployed; new accounts require email confirmation |
| AWS SAM, CloudFormation | Infrastructure definition and deployment | Serverless stack deployed; optional GPU resources prepared |

### Security and data handling

- Keep S3 media private and use time-limited authorized access for uploads and downloads.
- Validate invitations before granting guest access. Revoking an invitation prevents further authorized use of that invitation.
- Keep credentials, private recordings, database files and generated models out of source control.
- Use media you own or have permission to process and publish. Uploaded faces and voices can be sensitive.
- Limit GPU concurrency and job duration in the cloud configuration. Review billing and quotas before deploying.

### Reconstruction quality

| Preset | Training steps | Intended use |
| --- | ---: | --- |
| Preview | 500 | Quick initial inspection |
| Balanced | 6,000 | More training for improved detail |
| High | 20,000 | Longer training for a refined result |

All three settings have been tested locally. The 20,000-step run produced visibly improved quality in the tested scene. Results depend on input coverage, motion, lighting and available GPU resources.

## Getting started

### Local application

Use Windows PowerShell from the repository root. Install Python 3.12, Node.js 22.12 or a compatible newer version, npm, and FFmpeg with `ffprobe` on PATH. Local Gaussian training also requires a compatible GPU and a Brush CLI installation. Install the dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix web ci
```

Brush is detected from common locations and PATH. If needed, set `$env:BRUSH_EXE` to the full path of `brush_app.exe` before starting the backend. Start the backend and frontend in separate PowerShell terminals from the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
npm run dev
```

Open http://127.0.0.1:5173/ in a browser. The frontend proxies API requests to port 8000. There is no `npm run dev:api` script; use the Python command above. For the optional local guest endpoint, first run `npm run build`, then run `.\.venv\Scripts\python.exe -m uvicorn backend.main:guest --host 127.0.0.1 --port 8001` in a third terminal. A phone cannot reach a server bound to localhost.

Local job data is stored in `backend/data` by default. Set `SNOWGLOBE_DATA` before starting the backend to use a different directory. The hosted application uses private S3 and DynamoDB storage.

### Try a memory

1. Create a memory and add overlapping photographs or videos of the same scene.
2. Generate a guest invitation or QR code and collect additional recordings.
3. Review audio alignment when recordings share audible events.
4. Choose a quality preset and start reconstruction.
5. Open the completed scene in the viewer. Rotate the camera, switch recordings or inspect coverage.

For better geometry, capture overlapping views from different positions with sharp detail and stable landmarks. Moving crowds, reflective surfaces, low light and disconnected viewpoints can reduce reconstruction quality.

### Earlier standalone prototype

The repository also provides a separate command-line route for audio checks and scene reconstruction using your own media. Its outputs include a sparse point cloud and a Brush training dataset. Train and export a Gaussian PLY in Brush for the Gaussian viewer.

```powershell
.\.venv\Scripts\python.exe snow.py sync .\camA.mp4 .\camB.mp4
.\.venv\Scripts\python.exe snow.py scene .\camA.mp4 .\camB.mp4 --seconds 10 --out runs\pair
```

Run these commands from the repository root. The standalone scene command expects short overlapping clips. Choose a fresh output directory for each run.

## AWS deployment

The deployed stack provides organizer authentication and a public guest entry point with private object storage and invitation checks. GPU reconstruction requires additional deployment and live validation. GitHub pushes can trigger Vercel frontend deployments; AWS backend changes require a separate SAM deployment. See [AWS_SETUP.md](AWS_SETUP.md) before updating the stack.

Before deploying the cloud GPU workflow

1. Review AWS_SETUP.md and the infrastructure template in the full repository.
2. Verify account permissions, billing, credit eligibility and the On-Demand G/VT vCPU quota in the chosen region.
3. Confirm the GPU quota and approve the estimated cost before creating billable resources.
4. Build and publish the worker image to ECR, deploy the infrastructure and validate a small reconstruction job.
5. Verify private upload, job status, scene playback and invitation revocation end to end.
6. Remove unneeded resources after testing and review billing.

The prepared starting profile is a single g4dn.xlarge worker with an NVIDIA T4. It requires 4 On-Demand G/VT vCPUs. The last recorded quota was zero; check the request's current status before proceeding. A live AWS GPU job has not been verified. GPU costs depend on runtime and regional rates, with storage and networking charged separately.

## Verification and limitations

- A local multi-input reconstruction registered 44 views and produced a Gaussian scene. Audio offsets and synchronized perspective switching were checked.
- Local testing covered uploads, invitations, revocation, reprocessing, persistence and viewer behavior.
- The 20,000-step training configuration was verified on an NVIDIA RTX 4050.
- The AWS guest endpoint was checked for authorized and unauthorized access. The cloud GPU workflow remains unverified on a live AWS GPU host.
- Reconstructed quality depends on visual overlap and scene motion. Audio synchronization needs shared sound and sufficient overlap.
- Static Gaussian scenes do not reproduce time-varying motion. Original video playback supplies the recorded movement.

## Project documentation

The full application documentation includes

- STATUS.md for implementation and verification checkpoints.
- ARCHITECTURE.md for component and data-flow details.
- AWS_SETUP.md for deployment prerequisites and AWS configuration.
- DEMO_GUIDE.md for the submission walkthrough.
- SUBMISSION.md for hackathon submission notes.

## Credits and media

SnowGlobe uses open-source tools including FFmpeg, COLMAP/PyCOLMAP, Brush, Three.js and Spark. Their respective licenses apply.

Use your own media or verify that you have the necessary rights and permissions before processing or publishing it.

AI-assisted development and presentation tools were used during the project.
