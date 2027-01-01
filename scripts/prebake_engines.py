"""Download the engine assets upstream would otherwise fetch on first use.

Run at image build time so the container needs no internet at runtime.
  lapse          the lapse binary (+ silero VAD model)  ~32 MB
  whisper        whisper-cli + ggml-base.bin            ~162 MB   (--whisper)

Everything is pinned here by version and SHA-256, because upstream's downloaders
take whatever is newest. tests/test_real_sync.py checks the result.

To bump lapse, change its two constants; the digest is in the release's
SHA256SUMS. To bump whisper.cpp, use a bNNNN build release (the vX.Y.Z releases
carry no binaries) and the digest GitHub shows for the ubuntu-x64 archive. The
model revision is a commit of huggingface.co/ggerganov/whisper.cpp.

Usage: python prebake_engines.py [--whisper]
"""

import hashlib
import io
import os
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

# Upstream looks for these assets inside its own package only if that directory
# is writable by the *running* user; otherwise it uses the per-user data folder
# ($XDG_DATA_HOME/AutoSubSync/...). The image runs as an arbitrary PUID, so the
# assets live in a fixed read-only location and docker/entrypoint.sh links the
# per-user folder to it.
ASSETS = os.environ.get("ASSY_ASSETS_DIR", "/opt/assy-assets")

LAPSE_VERSION = "2.6.1"
LAPSE_SHA256 = "d5262236f418312d63848d32484843037f8ea65a497eda40b3890ababa6c6460"  # linux-amd64.tar.gz
LAPSE_URL = f"https://github.com/Schwponaco-org/lapse/releases/download/v{LAPSE_VERSION}/lapse-linux-amd64.tar.gz"

WHISPER_BUILD = "b5907"  # whisper.cpp 1.9.6
WHISPER_SHA256 = "a6199027fe5b4239c84171d2bca4c0ff44ec86a515494d5a39b237b212d429bd"  # ubuntu-x64.tar.gz
WHISPER_URL = (f"https://github.com/ggml-org/whisper.cpp/releases/download/{WHISPER_BUILD}/"
               "whisper-bin-ubuntu-x64.tar.gz")
MODEL_NAME = "ggml-base.bin"
MODEL_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
MODEL_URL = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/{MODEL_REVISION}/{MODEL_NAME}"


def download(url: str, sha256: str, dest: Path) -> None:
    """Stream url to dest, keeping it only if the checksum matches."""
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != sha256:
        part.unlink()
        raise RuntimeError(f"{url}: SHA-256 is {digest.hexdigest()}, expected {sha256}")
    part.replace(dest)


def fetch_whisper(dest: Path) -> tuple[Path, Path]:
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / "whisper.tar.gz"
    download(WHISPER_URL, WHISPER_SHA256, archive)
    # Only what upstream keeps: whisper-cli and its libraries, flat, links included.
    with tarfile.open(archive, mode="r:gz") as tar:
        for member in tar.getmembers():
            name = os.path.basename(member.name)
            if name != "whisper-cli" and ".so" not in name:
                continue
            target = dest / name
            target.unlink(missing_ok=True)
            if member.issym() or member.islnk():
                target.symlink_to(os.path.basename(member.linkname))
            elif source := tar.extractfile(member):
                target.write_bytes(source.read())
    archive.unlink()
    exe = dest / "whisper-cli"
    exe.chmod(0o755)
    subprocess.run([str(exe), "--help"], capture_output=True, check=True,
                   env={**os.environ, "LD_LIBRARY_PATH": str(dest)})
    model = dest / MODEL_NAME
    download(MODEL_URL, MODEL_SHA256, model)
    return exe, model


def fetch_lapse(dest: Path) -> Path:
    with urllib.request.urlopen(LAPSE_URL, timeout=120) as response:
        archive = response.read()
    digest = hashlib.sha256(archive).hexdigest()
    if digest != LAPSE_SHA256:
        raise RuntimeError(f"lapse {LAPSE_VERSION}: SHA-256 is {digest}, expected {LAPSE_SHA256}")
    dest.mkdir(parents=True, exist_ok=True)
    # Flat layout, as upstream unpacks it: every file next to the binary.
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar.getmembers():
            source = tar.extractfile(member)
            if source:
                (dest / os.path.basename(member.name)).write_bytes(source.read())
    exe = dest / "lapse"
    exe.chmod(0o755)
    for needed in ("libonnxruntime.so", "silero_vad.onnx"):
        if not (dest / needed).is_file():
            raise RuntimeError(f"lapse {LAPSE_VERSION}: {needed} is not in the archive")
    version = subprocess.run([str(exe), "--version"], capture_output=True, text=True, check=True).stdout.strip()
    if version != LAPSE_VERSION:
        raise RuntimeError(f"lapse reports version {version!r}, expected {LAPSE_VERSION}")
    return exe


def main() -> int:
    exe = fetch_lapse(Path(ASSETS, "lapse"))
    print(f"lapse: {exe} (version {LAPSE_VERSION})")

    if "--whisper" in sys.argv[1:]:
        exe, model = fetch_whisper(Path(ASSETS, "whisper"))
        print(f"whisper: {exe} (build {WHISPER_BUILD}), {model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
