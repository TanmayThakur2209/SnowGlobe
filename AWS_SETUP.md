# SnowGlobe AWS runbook

## Cloud-native migration checkpoint — 20 Dec 2026

**Implemented locally, not deployed.** The live `snowglobe-demo` stack remains the earlier guest portal with the local organizer/worker path. `infra/template.yaml` now prepares an authenticated cloud organizer, separate cloud upload queue, SQS intake Lambda, ECR repository, pinned reconstruction container, and optional AWS Batch GPU environment. The new app build, Cognito login, owner-scoped DynamoDB state and direct S3 uploads are code-only until the stack is updated. No stack update, image push, new resource, media upload or GPU job was run in this checkpoint.

Read-only preflight in **ap-south-1** on 20 Dec: project `PAID / ACTIVE`, $160 credits reported, Batch/ECR control-plane APIs reachable, and both `g4dn.xlarge` and `g4dn.2xlarge` offered. EC2 quota `L-DB2E81BA` (**Running On-Demand G and VT instances**) remains **0 vCPUs**. The smallest configured profile is `g4dn.xlarge` at 4 vCPUs, so the minimum quota request is **4 vCPUs**; the `g4dn.2xlarge` fallback needs 8. The quota request is prepared below, not submitted.

Both instance types have one NVIDIA T4 with 16 GiB VRAM. `g4dn.xlarge` has 4 vCPUs/16 GiB host RAM; `.2xlarge` has 8 vCPUs/32 GiB host RAM. SnowGlobe's PyCOLMAP feature extraction, matching and mapper are configured for four CPU threads. The recorded 44-view reconstruction and 6,000-step Brush run (8,611 splats, 152 seconds including deliberate cooling pauses) fit the local 6-GiB GPU. This makes xlarge the lowest-cost plausible profile for the measured demo workload; AWS CUDA/Vulkan and host-memory use remain unmeasured. Use `.2xlarge` if cloud profiling finds the 12,000-MiB job reservation insufficient or processing time unacceptable. The larger instance has the same GPU VRAM, so it does not remove a T4 memory limit.

Current regional rate listings show approximately **$0.58/hour** for Linux `g4dn.xlarge` and **$0.828/hour** for `.2xlarge` (compute only). A planning window of 15–40 billed minutes is about **$0.15–$0.39** on xlarge or **$0.21–$0.55** on .2xlarge, before 64-GB EBS, public IPv4, storage, requests and transfer. This window is an assumption, not a cloud benchmark; provisioning time and total runtime are unknown. $160 credits do not prove service eligibility or prevent out-of-pocket charges. Current settled charges and spend-limit status are unverified. A hard $10 cap is not configured.

The template defaults to `EnableGpuJobs=false`. When enabled, xlarge has 4-vCPU maximum capacity and a 4-vCPU/12,000-MiB/one-GPU job; `.2xlarge` selects an 8-vCPU/26,000-MiB job and max 8 vCPUs. Both profiles have zero min/desired capacity, one GPU per job, a one-hour timeout and one attempt. On-Demand `BEST_FIT` enforces the configured max vCPUs. The worker reserves the instance's full vCPU capacity, limiting concurrent execution to one GPU job. Compute scales down to zero when idle. No Batch GPU resources are deployed in this checkpoint.

Quota request submitted 20 Dec, 02:01 IST: `93584fdce4d04b11ae8ccaa2c3c6e7e1GZm7oPXM`, currently `CASE_OPENED` (support case `179771245400381`, applied quota 0). Check its status using `aws service-quotas get-requested-service-quota-change --request-id 93584fdce4d04b11ae8ccaa2c3c6e7e1GZm7oPXM --region ap-south-1`. Check AWS Settings > Billing for the eligible credits and project spend settings before authorizing deployment.

The container reuses `backend.worker`'s existing FFmpeg/PyCOLMAP/coverage/camera-export code and Brush settings, pins Brush 0.3.0 and verifies its release archive checksum, and streams training output through a Linux PTY so DynamoDB receives actual Brush steps/ETA. The runtime has no laptop role, SQLite persistence, local worker, or local Python API dependency. An on-demand Batch EC2 host uses the AWS GPU ECS AMI, private S3/DynamoDB task credentials, one job slot, and scales down to zero. The SQS intake uses a separate queue so the currently deployed `Deliveries` queue and its local relay consumer remain available.

CloudShell in ap-south-1 is the prepared browser editor: its `edit` command provides AWS's visual editor and its standard home directory persists 1 GB per Region for 120 days after last use. Source-only import instructions are in [CLOUD_DEV.md](CLOUD_DEV.md). It is not a GPU runtime or production host.

### Deployment gates and exact manual action

1. In AWS Service Quotas for EC2 in ap-south-1, request **Running On-Demand G and VT instances** from 0 to **4 vCPUs** (one `g4dn.xlarge`). If the runtime requires `.2xlarge`, request 8 instead. Suggested request note: “One temporary AWS Batch GPU worker for SnowGlobe reconstruction; four vCPUs, one NVIDIA T4 host, one job at a time, and compute scales to zero. This quota supports a short validation reconstruction only.” Prepared CLI request (not run): `aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-DB2E81BA --desired-value 4 --region ap-south-1`.
2. Confirm the project remains `PAID / ACTIVE`; check eligible credits and actual spend in **AWS Settings → Billing**. There is no configured hard $10 cap verified here. Keep `EnableGpuJobs=false` until user approval of the specific first GPU job.
3. Use a public subnet in the default VPC with an internet gateway and public IPv4 assignment for the ephemeral Batch EC2 instance. No NAT Gateway is used. The template requires `BatchVpcId` and comma-separated `BatchSubnetIds` when enabling GPU.
4. Build and push the checked image to the stack's private ECR repository. Then update the stack with `EnableGpuJobs=true`, `BatchInstanceType=g4dn.xlarge`, the VPC and public subnet IDs. The queue starts with zero desired instances and can launch at most one host/job. Select `BatchInstanceType=g4dn.2xlarge` and quota 8 only if profiling requires it.
5. Before upload, use only footage with explicit publication consent. Verify private bucket policy, CloudShell/source package exclusions and release deployment behavior.

### Prepared deployment commands (not run)

Deploy the serverless cloud application with GPU jobs disabled first. This updates the existing guest stack, keeps its API URL and local relay queue, and adds Cognito, owner-scoped organizer routes, a second SQS queue, DynamoDB owner index and ECR. It does not create Batch GPU compute while `EnableGpuJobs=false`.

```powershell
npm.cmd --prefix web run build
$env:SNOWGLOBE_CLOUD_BUILD = '1'
.\.venv\Scripts\python.exe infra\stage.py
Remove-Item Env:SNOWGLOBE_CLOUD_BUILD
$sam = Join-Path $env:USERPROFILE '.local\bin\sam.exe'
& $sam validate --lint --template-file infra\template.yaml --region ap-south-1
& $sam build --template-file infra\template.yaml
& $sam deploy --template-file .aws-sam\build\template.yaml --stack-name snowglobe-demo --region ap-south-1 --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides EnableGpuJobs=false
```

After quota reaches 4 vCPUs and the first GPU job is explicitly approved, build/push the pinned container to the private ECR repository output, then update the stack. These commands create an image in ECR but do not start a GPU instance; a Batch job is started only by an organizer's reconstruction request.

```powershell
$repo = aws cloudformation describe-stacks --stack-name snowglobe-demo --region ap-south-1 --query "Stacks[0].Outputs[?OutputKey=='EcrRepositoryUri'].OutputValue | [0]" --output text
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin ($repo.Split('/')[0])
$image = "${repo}:latest"
.\.venv\Scripts\python.exe infra\fetch_brush_linux.py
docker buildx build --build-context brush-source=cache/brush-linux --load -f infra/reconstruction/Dockerfile -t $image .
docker push $image
$vpcId = '<default-vpc-id>'
$subnets = '<comma-separated-public-subnet-ids-with-auto-assigned-public-ip>'
$sam = Join-Path $env:USERPROFILE '.local\bin\sam.exe'
& $sam deploy --template-file .aws-sam\build\template.yaml --stack-name snowglobe-demo --region ap-south-1 --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides EnableGpuJobs=true BatchInstanceType=g4dn.xlarge BatchVpcId=$vpcId BatchSubnetIds=$subnets
```

Open the HTTPS `GuestOrigin` stack output. Sign up/sign in with Cognito for organizer controls; guests use the separate QR/link. Confirm storage privacy and billing before enabling the job. **No deployment is authorized by these prepared commands; do not run the GPU-enable update until the quota and job approval gates are met.**

AWS Batch GPU scheduling requires NVIDIA-backed instance types and `GPU` resource requirements; Batch selects its GPU ECS AMI for managed G4 compute environments. See [AWS Batch GPU jobs](https://docs.aws.amazon.com/batch/latest/userguide/gpu-jobs.html) and [GPU workload AMIs](https://docs.aws.amazon.com/batch/latest/userguide/batch-gpu-ami.html). `infra/fetch_brush_linux.py` downloads the official Brush v0.3.0 release and verifies its published SHA-256 before supplying a BuildKit named context. The local Linux image built successfully at 2.78 GB. In-image checks passed for Brush `--help`/shared libraries, PyCOLMAP CPU import, OpenCV, NumPy, FFmpeg and ffprobe. AWS's NVIDIA driver injection, Vulkan GPU discovery and actual Brush training are unverified without an authorized Batch host.

---

**Live guest stack deployed 20 Dec 2026 in ap-south-1 (Mumbai).** CloudFormation stack `snowglobe-demo` is `CREATE_COMPLETE`. Guest origin: https://45nnoqo8t0.execute-api.ap-south-1.amazonaws.com. The guest page returned HTTP 200, an unauthenticated invitation request returned 403, and an unsigned S3 object request returned 403. The media bucket has all public-access blocks enabled, SSE-S3 encryption, a non-public policy and seven-day object retention. DynamoDB is on-demand with TTL; SQS uses managed encryption and a dead-letter queue; API Gateway throttling is 5 requests/second with burst 30. No user media has been uploaded. The main organizer and Gaussian viewer remain local; this deployment exposes the guest contribution/view experience only.

The current plan is `PAID / ACTIVE`; `get-account-plan-state` reported $160 USD credits after deployment. Billing can lag, so check actual charges in AWS Settings > Billing. A spend limit was not verified; AWS spend limits exclude credits and have a $20 minimum, so they cannot enforce the previous $10 target. The low-traffic demo estimate is under $10, not a hard cap. No private concert footage or derivative has been uploaded.

The local RTX worker is **not connected yet**. A dedicated `snowglobe-local-worker` role has the stack's scoped worker policy, and Access Analyzer found no issues in its trust or permissions policy. However, STS assumption is denied because the current managed role lacks `sts:AssumeRole`; adding that one-action permission was blocked by an AWS-managed SCP explicit deny on `iam:PutRolePolicy`. Do not bypass the SCP. Ask AWS Support for the supported way to permit the managed project role to assume this dedicated worker role. The `snowglobe-worker` CLI profile is configured but currently fails to assume the role.

The separate, private build artifact bucket is `snowglobe-build-7e253ec3422840f4a873f90fd4886d43`; it has SSE-S3, public-access blocks and seven-day artifact expiration. Stack outputs are saved in ignored `.aws-sam/deploy-outputs.json`.

## Offline checks

### Run with AWS SAM CLI

SAM CLI 1.175.0 and Docker Desktop were used to validate and build the release candidate and invoke its packaged Lambda locally. Use the clean source checkout in cache/public-check (or a fresh source-only checkout). Build the frontend and run infra/stage.py first. In an isolated terminal from that checkout, run the following with Docker running.

```powershell
$sam = Join-Path $HOME '.local/bin/sam.exe'
$env:SAM_CLI_TELEMETRY = '0'
$env:AWS_ACCESS_KEY_ID = 'localtest'
$env:AWS_SECRET_ACCESS_KEY = 'localtest'
$env:AWS_SESSION_TOKEN = 'localtest'
$env:AWS_EC2_METADATA_DISABLED = 'true'
& $sam validate --lint --template-file infra/template.yaml --region ap-south-1
& $sam build --template-file infra/template.yaml
& $sam local start-api --template .aws-sam/build/template.yaml --region ap-south-1 --host 127.0.0.1 --port 8099
```

Open http://127.0.0.1:8099 for the packaged guest page. A GET to /api/memories/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/invite without a token must return 403. Dummy credentials isolate this test from the live project. SAM local runs the Lambda and HTTP gateway emulator. The existing Moto and Chrome smoke tests exercise authorized S3, DynamoDB and SQS flows in simulation. Close the isolated terminal before doing authenticated AWS work.

From the project root with [development dependencies](README.md#start-on-windows) and Chrome installed, run the following in PowerShell.

~~~powershell
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe infra/stage.py
.\.venv\Scripts\cfn-lint.exe infra/template.yaml
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m infra.smoke
~~~

Staging copies the Lambda entry point and built frontend into ignored .aws-sam/guest. No datasets, credentials or local database belong in that directory. The browser smoke test intercepts network traffic, uses synthetic bytes and mocks S3, SQS and DynamoDB. The separate integration test validates a generated PNG with the real local decoder and simulated object transfers. Neither establishes live IAM, TLS, gateway compression, browser CORS or actual billing.

## Seven-day cost estimate and guardrails

Planning estimate for ap-south-1, before credits and tax: assume 5 GB S3 Standard for seven days, 1,000 writes, 10,000 reads, at most 10 GB aggregate outbound, and light API traffic. Allow **$1-$4** and keep the **$10 target**. This is not a hard cap: public traffic, transfer, or unexpected use can raise costs. The current $160 credit reading exceeds this estimate, but does not guarantee future usage remains within credits. Monitor AWS Settings > Billing and tear down the stack after the demo. No EC2, GPU instance, NAT gateway or database server is used.
Recheck [S3](https://aws.amazon.com/s3/pricing/), [API Gateway](https://aws.amazon.com/api-gateway/pricing/), [Lambda](https://aws.amazon.com/lambda/pricing/), [DynamoDB](https://aws.amazon.com/dynamodb/pricing/on-demand/) and [SQS](https://aws.amazon.com/sqs/pricing/) before approval. Public asset requests can incur cost. Set budget alerts at $5 and $8 and review billing daily.

## Account check

Use a temporary non-root deployment profile. See [AWS CLI sign-in](https://docs.aws.amazon.com/signin/latest/userguide/command-line-sign-in.html) and [account plan reference](https://docs.aws.amazon.com/cli/latest/reference/freetier/get-account-plan-state.html). Keep identity details private.

~~~powershell
$region = 'ap-south-1'
$stack = 'snowglobe-demo'
aws login --region $region
aws sts get-caller-identity --region $region
aws freetier get-account-plan-state --region $region --query '[accountPlanType,accountPlanStatus,accountPlanRemainingCredits,accountPlanExpirationDate]'
~~~

Check AWS Settings > Billing for plan, remaining credits and current charges. Paid-plan usage beyond credits can be billed; the credit balance is not a spending cap. Service access for IAM, CloudFormation, API Gateway HTTP APIs, Lambda, CloudWatch Logs, S3, DynamoDB and SQS was verified in ap-south-1 for this deployment. Recheck status and quotas before future changes.

## Re-deploy only after explicit approval

The following **will transfer code and create resources**. Only proceed with approval for those actions and separately cleared demo inputs. First run the offline checks, inspect .aws-sam/guest and confirm the chosen account. Use AWS CLI v2, deployment credentials and a fresh private artifact bucket dedicated to this stack. The bucket location constraint matches the selected project Region.

~~~powershell
$artifact = 'snowglobe-build-' + [guid]::NewGuid().ToString('N')
aws s3api create-bucket --bucket $artifact --region $region --create-bucket-configuration LocationConstraint=$region
aws s3api put-public-access-block --bucket $artifact --public-access-block-configuration 'BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true' --region $region
aws cloudformation package --template-file infra/template.yaml --s3-bucket $artifact --output-template-file .aws-sam/packaged.yaml --region $region
aws cloudformation deploy --template-file .aws-sam/packaged.yaml --stack-name $stack --capabilities CAPABILITY_IAM --region $region
$output = (aws cloudformation describe-stacks --stack-name $stack --region $region | ConvertFrom-Json).Stacks[0].Outputs
$values = @{}
$output | ForEach-Object { $values[$_.OutputKey] = $_.OutputValue }
$values
~~~

Record stack outputs privately. Check the generated endpoints and media controls before sharing any link.

~~~powershell
aws cloudformation describe-stacks --stack-name $stack --region $region --query 'Stacks[0].StackStatus'
aws s3api get-public-access-block --bucket $values.Bucket --region $region
aws s3api get-bucket-encryption --bucket $values.Bucket --region $region
aws s3api get-bucket-policy-status --bucket $values.Bucket --region $region
aws s3api get-bucket-lifecycle-configuration --bucket $values.Bucket --region $region
aws sqs get-queue-attributes --queue-url $values.Queue --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible --region $region
aws s3 ls "s3://$($values.Bucket)/snow/" --recursive --summarize --region $region
Invoke-WebRequest -UseBasicParsing -Uri $values.GuestOrigin | Select-Object StatusCode
~~~

Use CloudWatch request counts and the Billing console for actual usage. Billing can lag. Avoid paid Cost Explorer API calls for this demo. An unsigned GET must target a known existing object. A 403 on an unknown key alone proves little.

The stack creates the `WorkerPolicy`; a dedicated `snowglobe-local-worker` role exists and has that policy attached. Its trust and permission policies were validated by IAM Access Analyzer with zero findings. The current managed source role is blocked from assuming it, and an AWS-managed SCP explicitly denied the required permission change. Do not start the cloud organizer with the broader `default` profile. Ask AWS Support for the supported way to allow the managed source role to assume this dedicated role. Once resolved, verify the worker profile first, then run the local worker:

~~~powershell
$env:AWS_PROFILE = 'snowglobe-worker'
$env:AWS_DEFAULT_REGION = 'ap-south-1'
aws sts get-caller-identity --profile snowglobe-worker --region ap-south-1
if ($LASTEXITCODE -ne 0) { throw 'Worker role assumption is still blocked' }
$env:SNOWGLOBE_BUCKET = $values.Bucket
$env:SNOWGLOBE_TABLE = $values.Table
$env:SNOWGLOBE_QUEUE = $values.Queue
$env:GUEST_ORIGIN = $values.GuestOrigin
$env:SNOWGLOBE_DATA = Join-Path $PWD 'cloud-demo-data'
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
~~~

Stop the old organizer first after its GPU job finishes. Keep one organizer and start Vite separately. The hosted guest app replaces the need for port 8001 during cloud use. Never expose 8000 or Vite externally. Use the dedicated empty data folder. Local memories remain in backend/data. Close the cloud terminal and restart from a clean shell with [local commands](README.md#start-on-windows) to return to local storage.

## Live acceptance checklist

1. Verify the guest HTTPS root requests an invitation. Check bucket public access block, encryption, TLS denial, lifecycle and an unsigned object GET returning access denied. Ensure the phone cannot list memories or start jobs.
2. Issue a one-hour add link, scan its QR on a physical phone over mobile data and contribute only consented media. Confirm S3 CORS, signed conditional PUT, SQS delivery, local validation and receipt in My Memories. Inspect the dead-letter queue if files stall. Guest tickets reserve their size upfront, up to 256 MiB per file and 1 GiB per invitation. A failed upload may require a new invitation.
3. The organizer starts Preview. Repeat the process request to verify conflict protection. Monitor the local GPU, check scene publication and confirm a second delivery does not add another file. SQS carries file notifications. Training remains serialized locally.
4. Create a separate view link. Opening it publishes the selected revision and its originals. Verify scene retrieval, source switching, denied writes and denied contributor downloads. Revoke both links, reload, then separately test natural expiration. DynamoDB checks expiry before TTL cleanup. Already issued upload URLs last up to five minutes and download URLs up to two minutes. Downloads already saved cannot be recalled.
5. Verify a new viewing link after reprocessing. The prior link represents a snapshot. The local worker must be online to receive contributions and update stages. One recent transfer per hosted invitation is displayed. S3 objects expire after seven days independently of renewed links.

## Teardown the current deployment

Stop the cloud worker and close its credential session. Use the deployment profile. Restore the variables above, verify that both buckets are exclusively for this stack and inspect contents before removal. These commands permanently delete demo objects and artifacts. They do not remove local files.

~~~powershell
$artifact = 'snowglobe-build-7e253ec3422840f4a873f90fd4886d43'
$workerRole = 'snowglobe-local-worker'
Remove-Item Env:AWS_PROFILE -ErrorAction SilentlyContinue
aws sts get-caller-identity --region $region
aws s3 ls "s3://$($values.Bucket)/" --recursive --region $region
aws s3 ls "s3://$artifact/" --recursive --region $region
if (-not $values.Bucket -or -not $artifact -or $stack -ne 'snowglobe-demo') { throw 'Verify deployment variables first' }
aws iam detach-role-policy --role-name $workerRole --policy-arn $values.WorkerPolicyArn
aws iam delete-role --role-name $workerRole
aws s3 rm "s3://$($values.Bucket)/snow/" --recursive --region $region
aws cloudformation delete-stack --stack-name $stack --region $region
aws cloudformation wait stack-delete-complete --stack-name $stack --region $region
aws s3 rb "s3://$artifact" --force --region $region
~~~

Check stack events for deletion failures. Confirm the API, queues, logs, table, buckets and managed policy are gone. Recheck billing and remove temporary budget alerts if desired.
