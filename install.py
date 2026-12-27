"""Deploy from Google Cloud Shell or a Linux amd64 workstation."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import uuid
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
TF_VERSION = "1.17.3"
TF_SHA256 = "c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510"


@contextmanager
def terraform_cli():
    """Use the installed CLI when compatible, otherwise bootstrap Cloud Shell locally."""
    if shutil.which("terraform"):
        info = subprocess.check_output(["terraform", "version", "-json"], timeout=30)
        version = json.loads(info)["terraform_version"]
        if re.fullmatch(r"1\.\d+\.\d+", version) and tuple(map(int, version.split("."))) >= (1, 17, 3):
            yield "terraform"
            return
    if not (os.getenv("CLOUD_SHELL") and platform.system() == "Linux"
            and platform.machine() == "x86_64"):
        raise RuntimeError(f"Install Terraform >= {TF_VERSION}, < 2")
    print(f"Downloading Terraform {TF_VERSION} for this Cloud Shell run", flush=True)
    url = f"https://releases.hashicorp.com/terraform/{TF_VERSION}/terraform_{TF_VERSION}_linux_amd64.zip"
    with tempfile.TemporaryDirectory(dir=Path.home()) as directory:
        archive = Path(directory) / "terraform.zip"
        with urlopen(url, timeout=90) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != TF_SHA256:
            raise RuntimeError("Terraform CLI archive checksum mismatch. Stopping.")
        with ZipFile(archive) as bundle:
            binary = Path(bundle.extract("terraform", directory))
        binary.chmod(0o700)
        yield str(binary)


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def preflight(action, project):
    tools = [] if action == "destroy" else ["gcloud", "docker"]
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        raise RuntimeError("Missing tools: " + ", ".join(missing))
    if action == "destroy":
        return

    checks = [
        (["docker", "info"], "Check Docker daemon access"),
        (["docker", "buildx", "version"], "Install Docker Buildx"),
        (["gcloud", "auth", "print-access-token"], "Authorize Cloud Shell or check the active gcloud login"),
        (["gcloud", "projects", "describe", project], "Check project ID and read access"),
    ]
    for command, hint in checks:
        result = subprocess.run(command, stdout=subprocess.DEVNULL, timeout=120)
        if result.returncode:
            raise RuntimeError(hint)


def deploy(action, project, region, bucket, invoker=None, quota_project=None):
    quota_project = quota_project or project
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", quota_project):
        raise ValueError("Expected a standard quota project ID")
    # Only this process and its children inherit the selected projects.
    os.environ.update(GOOGLE_CLOUD_PROJECT=project, CLOUDSDK_CORE_PROJECT=project,
                      GOOGLE_CLOUD_QUOTA_PROJECT=quota_project,
                      CLOUDSDK_BILLING_QUOTA_PROJECT=quota_project)
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError("Expected a standard project ID")
    if not re.fullmatch(r"[a-z]+-[a-z]+[0-9]+", region):
        raise ValueError("Expected a regional location")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Supply a bucket name without gs://")
    if invoker is not None:
        invoker = normalize_invoker(invoker)
    preflight(action, project)
    if invoker is None:
        account = subprocess.check_output(
            ["gcloud", "config", "get-value", "account"], text=True, timeout=30).strip()
        invoker = normalize_invoker(account)
    with terraform_cli() as cli:
        provision(action, project, region, bucket, invoker, cli)


def normalize_invoker(value):
    if ":" not in value:
        value = "user:" + value
    if not re.fullmatch(r"(user|group):[^:@\s]+@[^:@\s]+", value) or value.endswith(".gserviceaccount.com"):
        raise ValueError("Provide --invoker with a user email, user:email or group:email")
    return value


def provision(action, project, region, bucket, invoker, cli):
    version = (ROOT / "VERSION").read_text().strip()
    print(f"Hello {version} | {action} | {project} | {region} | gs://{bucket}/hello/{project}", flush=True)
    print(f"Invoker {invoker} | quota project {os.environ['GOOGLE_CLOUD_QUOTA_PROJECT']}", flush=True)
    tf = [cli, "-chdir=infra"]
    values = [f"-var=project={project}", f"-var=region={region}", f"-var=invoker={invoker}"]
    try:
        run(*tf, "init", "-reconfigure", "-lockfile=readonly", f"-backend-config=bucket={bucket}",
            f"-backend-config=prefix=hello/{project}")
        run(*tf, "validate")
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Terraform setup failed. For 403 check quota project serviceusage.services.use "
                           "and bucket object access. For checksum errors see README troubleshooting.") from error
    if action == "check":
        print("Setup checks passed. No apply was run.")
        return
    host = f"{region}-docker.pkg.dev"
    repo = f"{host}/{project}/hello/web"
    if action == "destroy":
        # The provider validates the required image even for a destroy-only plan.
        # Terraform deletes by state ID. This placeholder must never reach apply.
        run(*tf, "destroy", *values, f"-var=image={repo}@sha256:{'0' * 64}")
        return

    # Provision the registry before an image can exist. Always follow with a full apply.
    run(*tf, "apply", *values, "-target=google_artifact_registry_repository.images")
    run("gcloud", "auth", "configure-docker", host, "--quiet")
    with tempfile.TemporaryDirectory() as directory:
        metadata = Path(directory) / "image.json"
        run("docker", "buildx", "build", "--platform=linux/amd64", "--pull", "--push",
            "--provenance=false", "--metadata-file", str(metadata),
            "-t", f"{repo}:{version}-{uuid.uuid4().hex}", "app")
        digest = json.loads(metadata.read_text())["containerimage.digest"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Invalid image digest")
    run(*tf, "apply", *values, f"-var=image={repo}@{digest}")
    print(f"gcloud run services proxy hello --project={project} --region={region}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "install", "destroy"])
    parser.add_argument("--invoker", help="User email or group:email. Defaults to the active gcloud user.")
    parser.add_argument("--quota-project", help="Defaults to the deployment project")
    for key in ("project", "region", "bucket"):
        parser.add_argument("--" + key, required=True)
    try:
        deploy(**vars(parser.parse_args()))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Installation command failed: {error}\n")
