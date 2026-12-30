"""Download the engine assets upstream would otherwise fetch on first use.

Run at image build time so the container needs no internet at runtime.
  lapse          the lapse binary (+ silero VAD model)  ~32 MB
  whisper        whisper-cli + ggml-base.bin            ~162 MB   (--whisper)

lapse is pinned here (version and SHA-256) because upstream's downloader can
only fetch the latest release. To bump it, change both constants; the digest is
in the release's SHA256SUMS. tests/test_real_sync.py checks the result.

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
        from main import cli  # noqa: F401  (puts upstream's main/ dir on sys.path)
        from resources import whisper_download

        whisper_download.DIST_BIN_PATH = os.path.join(ASSETS, "whisper")
        cli_path, model_path = whisper_download.ensure_whisper(log_cb=print)
        print(f"whisper: {cli_path}, {model_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
