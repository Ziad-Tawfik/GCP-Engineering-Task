# Hello on Google Cloud

One installation per dedicated, billed test project. The customer builds the image locally and owns the registry,
Terraform state and deployment. No vendor account or service account key is needed.

## Design and assumptions

A browser loads static HTML and JavaScript from Cloud Run. The script fetches `GET /api/message` on the same origin and
uses textContent to display the result. Flask reads the Firestore Native document `hello-db/messages/home` on every
request. Terraform owns its text field and seeds **Hello world**. A failed or invalid read returns HTTP 503. Serving
both routes from one non-root Gunicorn container keeps one access policy and avoids CORS and browser credentials for
Firestore.

The Cloud Run endpoint is internet reachable with IAM authentication required. Assume organization policy permits this
ingress, Google-managed encryption and a regional database. Check inherited IAM grants before deploying. Existing
project or organization invokers may also have access. The runtime identity can get documents across the dedicated
database through a conditional custom role. Keep unrelated data out of it. Cloud Run scales to zero with a configured
maximum of three instances. Cold starts are acceptable. Set a budget alert as reads, compute, logs and retained images
can cost money.

## Quick start in Google Cloud Shell

Open Cloud Shell in the intended project and accept **Authorize** when prompted. Use the built-in identity. Skip both
`gcloud auth login` and `gcloud auth application-default login` and skip ADC quota configuration. No Python packages
need installing on the host. The application dependencies are installed inside Docker.

### Before you start

- Choose a fresh project with Service Usage and Cloud Resource Manager enabled, and a region shared by Cloud Run,
  Artifact Registry and Firestore, e.g. us-central1. Reserve the names in infra/main.tf. Do not reuse existing
  resources.
- Supply an existing private GCS state bucket with uniform access, public access prevention, versioning and restricted
  access. Grant the deployer Storage Object Admin on this dedicated bucket. State includes the document and IAM
  metadata. Keep the bucket and project fixed across runs.
- Use a trusted, temporary deployment identity. Example project roles are Service Usage Admin, Service Usage Consumer,
  Artifact Registry Administrator, Cloud Run Admin, Service Account Admin, Service Account User, Role Administrator,
  Project IAM Admin and Cloud Datastore Owner. Include project read access. These grants are powerful, especially IAM
  changes. Prefer equivalent scoped permissions and revoke elevated access after use.

Use a fresh Bash session, the default Terraform workspace and the same account for Docker and gcloud. Cloud Shell needs
Python 3.9+, gcloud, a running Docker daemon and Buildx. If Terraform 1.17.3 or newer in the 1.x series is unavailable,
the installer downloads the pinned Terraform 1.17.3 Linux amd64 CLI from releases.hashicorp.com into a temporary
directory, verifies SHA-256 and removes it on exit. This fallback requires the Cloud Shell environment variable
`CLOUD_SHELL` and internet access.

### Upload and check

Upload `hello.zip` and `hello.zip.sha256` into a clean directory. Verify the checksum against the trusted release value
before extracting. If working from source, start in the directory containing install.py and skip extraction.

```bash
sha256sum -c hello.zip.sha256 && unzip hello.zip && cd hello
```

Confirm the active account and enter your actual project ID and existing state bucket name. Adjust the region before the
first install.

```bash
gcloud auth list --filter=status:ACTIVE
gcloud config get-value project
read -rp 'Deployment project ID: ' PROJECT
read -rp 'State bucket name without gs://: ' BUCKET
REGION=us-central1
args=(--project "$PROJECT" --region "$REGION" --bucket "$BUCKET")
python3 install.py check "${args[@]}"
```

The active gcloud user gets permission to invoke the service by default. To select a different user or group, append one
option to the array before checking and installing, for example `args+=(--invoker group:team@example.org)`. Both bare
emails and `user:tester@example.org` work. Keep these arguments for upgrades and removal. Changing the invoker replaces
the managed grant.

The installer sets the deployment and quota projects for its own subprocesses. If your organization requires a separate
quota project, append `args+=(--quota-project YOUR_QUOTA_PROJECT_ID)`. Check the printed account, project, bucket and
region. The check runs preflight, initializes the GCS backend and validates Terraform without applying changes. It
cannot prove every deployment permission or test the image build.

### Deploy

After a successful check, in the same terminal run

```bash
python3 install.py install "${args[@]}"
```

Review each plan and type yes to approve changes. The first targeted apply enables APIs and creates the registry so the
image can be pushed. A targeting warning is expected. The installer configures the Docker credential helper for that
regional host, builds and pushes a uniquely tagged image, then runs a full apply. State is locked per Terraform
operation under hello/PROJECT in the bucket. Run only one installation at a time. Stop if a plan proposes unexpected
replacement or deletion.

## Verify and operate

Before provisioning, the installer checks tool availability, Docker daemon access, Buildx, the gcloud login and project
visibility. Terraform initialization checks state access and uses the locked provider. Confirm billing and deployment
permissions separately. Destroy skips Docker checks. Supply an explicit invoker to run destroy without gcloud account
discovery.

Cloud Run probes `GET /healthz` on startup. It returns `ok` without a database read. Use the message endpoint below to
verify Firestore connectivity. The page offers a retry button if the API fails or takes longer than 20 seconds.

As an authorized tester with gcloud signed in, run the printed proxy command. The proxy needs service metadata read
access (run.services.get, e.g. Cloud Run Viewer on the service, granted separately by the platform team) in addition to
the installed invoker grant.

```bash
gcloud run services proxy hello --project="$PROJECT" --region="$REGION"
```

In Cloud Shell choose **Web Preview > Preview on port 8080**. On a workstation open http://localhost:8080/ and check for
**Hello world**. In another terminal run `curl -fsS http://localhost:8080/api/message` and expect JSON with message
equal to Hello world. An unauthenticated curl to the Terraform URL should be denied. Stop the proxy with Ctrl+C.

## Troubleshooting

- **OAuth scope changed or ADC missing**  
  reopen Cloud Shell with the intended account, accept authorization and retry the check. Avoid manual browser-code
  login in Cloud Shell. Never share tokens or verification codes.
- **Backend 403**  
  verify the printed quota project and the effective `serviceusage.services.use` permission there (Service Usage
  Consumer). Separately check Storage Object Admin on the state bucket for the deployment identity. A project role on
  the application project may give no access to a bucket in another project. Use IAM Troubleshooter before adding
  grants.
- **Provider checksum mismatch**  
  use a fresh extraction of the verified release with its Linux lock file. Retry in a clean shell with no custom
  provider cache or mirrors. Keep the lock file and checksum verification enabled. If it still fails, stop and verify
  the provider source with your platform team.
- **Missing tools**  
  run `docker info` and `docker buildx version`. Restart Cloud Shell if Docker is unavailable. For a workstation use
  Linux amd64 with Terraform 1.17.3+ (1.x), Docker Buildx, Python 3.9+ and gcloud. Only on a local workstation,
  configure gcloud and Application Default Credentials with your approved login method.
- **Lost shell session**  
  recreate the same args array, including any invoker and quota overrides, then rerun check before proceeding.

For a Cloud Run 403 check the active identity, inherited policy and IAM propagation. For a 503 inspect
`gcloud run services logs read hello --project="$PROJECT" --region="$REGION" --limit=30`, the database grant and the
document. After a transient failure rerun the same install command. This also deploys updates and reconciles manual
document edits. Each build can leave another image in the registry. To roll back, reinstall a reviewed previous source
version after checking the plan.

## Remove

For older installations, unpack this release in a fresh directory and reuse the original project, state bucket, region
and invoker. Run destroy directly, even if installation stopped after registry creation. No upgrade apply or image
rebuild is needed. The installer supplies a zero digest only to the Terraform destroy command because the provider
validates the required image field even during deletion. Terraform uses the resource IDs in state for teardown. If the
plan is empty unexpectedly, verify the bucket, prefix and workspace before proceeding.

With the same variables and permissions run `python3 install.py destroy "${args[@]}"`. Review before confirming.
Deletion protection is disabled for this disposable environment. This deletes the service, database including all
documents, registry including all images, runtime account and managed grants and role. Enabled APIs, state bucket and
its history, local Docker settings and project remain. A recently deleted custom role may need restoring before
immediate reuse.

## Build the handoff

After any provider upgrade, run `terraform -chdir=infra providers lock -platform=linux_amd64 -platform=windows_amd64`
before packaging. Review the signer and lock file changes. Refresh the Linux h1 checksum in package.py from the signed
Linux provider lock result. The installer uses a read-only lock file, so it needs the unpacked provider checksum for the
target platform in advance.

Set the release number in `VERSION` before packaging. It travels inside the ZIP and prefixes each unique image tag. The
archive uses fixed timestamps and permissions so rebuilding unchanged files with the same toolchain yields the same
checksum.

From the source root run `python3 package.py`. Send `dist/hello.zip` and communicate the SHA-256 checksum through a
trusted channel. The script includes only listed files, including the Terraform provider lock. No cloud credentials are
needed to package it.

The archive contains source. Installation needs network access to Terraform Registry, Docker Hub, PyPI and Google APIs.
The Python 3.15.3 base image is pinned by digest and direct Python dependencies are pinned. Transitive dependencies can
change between builds. For controlled releases lock those too, scan and approve the image before the final apply. Cloud
Run receives the pushed digest.

## Local checks

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r app/requirements.txt
.venv/bin/python -m unittest -v test_hello
terraform -chdir=infra fmt -check
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
```

Tests inject a reader and simulate external deployment commands. Run the verification above to exercise real IAM,
container startup and database reads.
