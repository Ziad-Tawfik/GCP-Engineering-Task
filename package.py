"""Build only from reviewed source paths. Never recurse into local state."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

FILES = (
    "README.md", "VERSION", ".gitignore", "package.py", "install.py", "test_hello.py",
    "infra/main.tf", "infra/variables.tf", "infra/outputs.tf", "infra/.terraform.lock.hcl",
    "app/Dockerfile", "app/.dockerignore", "app/main.py", "app/requirements.txt",
    "app/static/index.html", "app/static/message.js", "app/static/style.css",
)


def build():
    root = Path(__file__).resolve().parent
    # Refresh from the signed linux_amd64 provider when changing provider versions.
    linux_hash = "h1:es4kOf5hndCahoF3bLHmsLKX93JpkeuThvKQ4Pnm6m8="
    if linux_hash not in (root / "infra/.terraform.lock.hcl").read_text():
        raise RuntimeError("Missing reviewed Linux provider checksum. See README release steps.")
    archive = root / "dist/hello.zip"
    archive.parent.mkdir(exist_ok=True)
    with ZipFile(archive, "w", ZIP_DEFLATED) as output:
        for name in FILES:
            # Fixed timestamps and permissions keep local metadata out of the release.
            entry = ZipInfo("hello/" + name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            output.writestr(entry, (root / name).read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(archive) as result:
        if result.testzip() is not None:
            raise RuntimeError("Archive integrity check failed")
    checksum = sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_bytes(f"{checksum}  hello.zip\n".encode())
    print(archive, checksum)


if __name__ == "__main__":
    build()
