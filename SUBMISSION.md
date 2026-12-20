# SnowGlobe · AWS Winter Hacks 2026

**Don't just watch your memories. Step inside them.**

Everyone films a different part of the same celebration. Finding the moment when two clips overlap is difficult. Knowing which angle nobody captured is harder.

SnowGlobe lets an organizer collect videos and photos through expiring invitations. Audio correlation aligns video clocks. Shared landmarks anchor separate camera paths in a static Gaussian reconstruction. Pause the timeline, switch recordings, leave the recorded path or inspect where another viewpoint could help. The original videos preserve motion. The coverage map reports evidence from observed landmarks and leaves unseen space unknown.

## What works today

The Windows pipeline uses FFmpeg, OpenCV, PyCOLMAP and Brush on a local RTX 4050. Spark renders the result in Three.js. A controlled Madrid test recovered a 1.25-second offset between excerpts from one walk. In another local study, adding a third video increased registration from 30 to 44 views. A 6,000-step run produced 8,611 splats and improved mean training-view PSNR by 2.88 dB compared with Preview. The models used different training settings and the longer run included cooling pauses. The second study captured a screen playing a performance. No rights to publish those files are recorded. Keep the visual demonstration limited to cleared material.

## AWS implementation and evidence

The SAM template defines API Gateway, Lambda, DynamoDB, SQS, a dead-letter queue and encrypted private S3. The hosted guest app requests scoped uploads. The laptop consumes notifications and validates media. The organizer initiates training. Short-lived signed reads make the published revision available to viewers. GPU processing remains on the laptop.

**Local AWS validation.** AWS SAM CLI 1.175.0 validated and built the template. Both local Lambda invocation and the local API returned 200 for the guest page and 403 for an unauthorized invitation. Chrome exercised the staged guest interface with intercepted requests. Moto tests covered authorization, transfer, duplicate delivery, expiry, revocation and publication using synthetic fixtures. Live project provisioning remains blocked. See [architecture](ARCHITECTURE.md), [evidence](README.md#verification), [AWS setup](AWS_SETUP.md) and [2:45 script](DEMO_GUIDE.md).

## Credits and disclosure

The Madrid demo derives from [POPtravel's Christmas lights walk](https://commons.wikimedia.org/wiki/File:Walking_in_MADRID_-_Spain_-_Christmas_Lights_-_4K_60fps_(UHD).webm), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Changes include clips, resizing, undistortion, estimated poses and Gaussian reconstruction. See [attribution](README.md#attribution). OpenAI ChatGPT and Codex assisted with design, implementation, testing, debugging and documentation.

## Release gate

Review [competition rules](https://www.wemakedevs.org/aws/winter/rules), including AWS usage and eligibility. Obtain fresh deployment, media and publication approvals. Verify the live phone workflow before claiming it. Review all release files for credentials, personal data and licence compliance. Add public repository and video links only after approval. No submission has been published.
