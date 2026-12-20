# SnowGlobe architecture

```mermaid
flowchart LR
 subgraph CloudNative [Prepared cloud-native path; not deployed]
  U[Browser HTTPS app] -->|Cognito JWT| OAPI[API Gateway organizer routes]
  U -->|Short-lived PUT| S3[(Private S3 media and scenes)]
  GUEST[Guest contribution link] -->|Scoped invite token| GAPI[API Gateway guest routes]
  GAPI --> S3
  GAPI -->|Upload notice| CQ[Cloud SQS queue]
  CQ --> INTAKE[Lambda intake]
  OAPI --> ORG[Lambda organizer API]
  ORG --> META[(DynamoDB memories and jobs)]
  INTAKE --> META
  ORG -->|SubmitJob, once| BQ[AWS Batch GPU queue]
  BQ --> GPU[One g4dn.2xlarge at a time; min 0]
  GPU --> CV[FFmpeg and existing PyCOLMAP pipeline]
  CV --> BRUSH[Pinned Brush CLI training]
  BRUSH --> S3
  U -->|Authorized short-lived GET| S3
  U --> SPARK[Three.js and Spark viewer]
 end
 subgraph LocalDevelopment [Existing local mode preserved]
 O[Organizer on localhost] --> API[FastAPI]
 G[Guest app on separate listener] -->|Scoped bearer link| F[Guest API]
 F --> DB[(SQLite)]
 API --> DB
 O -->|Optional signed POST| S[(Private S3)]
 P[Phone with private link] --> GW[HTTPS API Gateway]
 GW --> L[Lambda guest app and API]
 L --> T[(DynamoDB invitations and upload tickets)]
 L -->|Completed object metadata| SQ[SQS]
 SQ -->|Long poll| W[Organizer relay]
 W -->|Local validation| D
 W -->|Stage and status| T
 API -->|Issue or revoke| T
 P -->|Conditional signed PUT| S
 S -->|Download for validation| W
 S -->|Short-lived signed GET| P
 F -->|Validate and retrieve| S
 F --> D[Isolated media folders]
 API --> D
 DB --> Q[Single local worker]
 D --> Q
 Q --> A[FFmpeg, Pillow, OpenCV, audio alignment]
 A --> C[CPU PyCOLMAP]
 C --> B[Brush on local GPU]
 C --> H[Camera tracks and coverage]
 B --> R[Gaussian PLY and camera JSON]
 H --> R
 R -->|Optional publish| S
 R --> V[Three.js and Spark]
 S -->|Signed scene GET| V
 end
```

## Trust boundary

Local mode remains available. In the prepared cloud mode the guest website/API is public, organizer API routes require a Cognito JWT, and guest contributions use scoped invitation tokens. Lambda serves the React bundle and private S3 URLs expire quickly. DynamoDB owns cloud memory state; an idempotent SQS consumer attaches uploads. AWS Batch runs the existing FFmpeg, PyCOLMAP and Brush path with one 8-vCPU NVIDIA instance at most, zero minimum capacity, and a one-hour timeout. Cloud Batch reads/writes private S3 and reports measured worker stages to DynamoDB. The local Windows worker role is not part of this cloud path. This path is not deployed; the G/VT quota is zero.

The organizer issues a viewing link for one published revision. It includes that revision's camera data, scene and original media, so obtain permission for all of them. Later revisions require a new link. Revocation blocks new signatures. It cannot recall downloaded data or immediately invalidate outstanding signatures. [Deployment boundaries](AWS_SETUP.md).

## Time and space

The first video defines event zero. Normalize 8 kHz mono waveforms, take first differences and compute overlap-normalized FFT correlation over up to 60 seconds. Reject weak peaks and competing matches outside 100 ms. The displayed heuristic is the smaller of three times the peak and five times its margin, clipped to [0,1]. It is not a calibrated probability. Event time equals local time plus offset. Original files and stream metadata survive processing. A manual offset overrides audio. Constant drift, edits and silent references require review. Uncertain sources can contribute geometry without synchronized playback.

Videos yield six candidates per second. Select up to three using Laplacian variance, corner count and thumbnail differences. Sampling times approximate the centers of resampled frames. Still images use EXIF orientation and available 35 mm equivalent focal length. Undated photos have no timeline association. The photo tour follows nearby poses and has no event-time meaning.

Per-source folders keep intrinsics separate. Sequential matching handles one video. Exhaustive cross-source matching handles mixed sets. COLMAP geometric verification and multi-view triangulation reject inconsistent observations. Moving subjects can still ghost because there is no person mask. Candidate models may overlap. Train the largest connected model with at least eight registered views and flag missing sources. The original inputs remain available for a retry. Camera-to-world matrices use Three.js axes, position interpolation and quaternion slerp. Brush runs in the same coordinates.

## Reading the map

For each triangulated point, keep actual track observations inside each undistorted camera frustum. Measure the widest angle between viewing rays. Bin landmarks in cubes with side 0.35 times the median camera distance from the median center. A strong cell needs at least three landmarks and median occupied-cell density or better, a median angle of at least 12 degrees, three median observations and median reprojection error at most two pixels. The remaining occupied cells are amber. Empty space is unknown. Cones mark poses. The line suggests a lateral move toward a wider baseline for a densely observed narrow-angle target. Check visibility and safety on location.

Per-source counts include shared and exclusive points. Under 2% exclusive is a redundancy hint. The previous and current model summaries compare measured counts. Rebuilding changes the coordinate system and grid, so count changes cannot establish an absolute coverage gain.

## Runtime

One organizer process claims queued SQLite rows, runs one child process at a time, logs tool output and stops the Windows process tree on cancellation. Startup recovers queued jobs and marks interrupted processing failed. Revisions use separate folders. Deleting the memory removes its tree. A hard crash can leave an orphan Brush process. Check Task Manager before restarting. Keep a single organizer process. Unknown progress stays indeterminate. No training ETA is inferred from one sample.
