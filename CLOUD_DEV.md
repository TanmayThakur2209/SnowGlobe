# Browser development on AWS

Use AWS CloudShell in **ap-south-1** as the low-cost browser workspace. It now includes AWS's visual code editor (`edit`) and shell tools, with 1 GB of private persistent home storage per Region at no charge. Home content is retained for 120 days after the last CloudShell session. CloudShell is an editor and development shell, not a GPU runtime; reconstruction runs in AWS Batch. AWS Cloud9 is closed to new customers, and CodeCatalyst stopped accepting new customers in 2025.

## Import this workspace

From the SnowGlobe project root in PowerShell, generate an archive that includes tracked project files and the cloud migration code while omitting status notes, credentials, datasets, models, databases and caches:

```powershell
.\.venv\Scripts\python.exe infra\package_cloudshell.py
```

In the AWS Console, select ap-south-1, launch CloudShell, use **Actions → Upload file** to upload `cache/cloudshell-source.zip`, then run:

```bash
mkdir -p ~/snowglobe && cd ~/snowglobe
unzip -o ~/cloudshell-source.zip
cd ~/snowglobe/SnowGlobe
edit README.md
```

The zip unpacks into `~/snowglobe/SnowGlobe`. Save project changes in the persistent home directory. Create a private Git remote later if you want normal clone/push workflows; this repository currently has no remote, and this guide does not publish it.

## Constraints

- Do not move datasets, generated PLY files, local SQLite databases, or credentials into CloudShell.
- CloudShell storage is private to the signed-in team member. Keep the archive under the 1 GB per-Region limit.
- CloudShell VPC environments do not have persistent home storage; use the standard CloudShell environment for this workspace.
- CloudShell is not the SnowGlobe production service and does not start local Python services or process reconstruction. The intended web app uses API Gateway, Lambda, private S3/DynamoDB and AWS Batch.
