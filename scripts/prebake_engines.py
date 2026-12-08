"""Download the engine assets upstream would otherwise fetch on first use.

Run at image build time so the container needs no internet at runtime.
  lapse          the lapse binary (+ silero VAD model)  ~32 MB
  whisper        whisper-cli + ggml-base.bin            ~162 MB   (--whisper)

Usage: python prebake_engines.py [--whisper]
"""

import os
import sys

# Upstream looks for these assets inside its own package only if that directory
# is writable by the *running* user; otherwise it uses the per-user data folder
# ($XDG_DATA_HOME/AutoSubSync/...). The image runs as an arbitrary PUID, so the
# assets live in a fixed read-only location and docker/entrypoint.sh links the
# per-user folder to it.
ASSETS = os.environ.get("ASSY_ASSETS_DIR", "/opt/assy-assets")


def main() -> int:
    from main import cli  # noqa: F401  (puts upstream's main/ dir on sys.path)
    from resources import lapse_download

    lapse_download.DIST_BIN_PATH = os.path.join(ASSETS, "lapse")

    lapse_download.download()
    silero = lapse_download.ensure_silero_vad()
    exe = lapse_download.installed(None)
    print(f"lapse: {exe} (version {lapse_download.current_version(exe) or 'unknown'}), silero: {silero}")

    if "--whisper" in sys.argv[1:]:
        from resources import whisper_download

        whisper_download.DIST_BIN_PATH = os.path.join(ASSETS, "whisper")
        cli_path, model_path = whisper_download.ensure_whisper(log_cb=print)
        print(f"whisper: {cli_path}, {model_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
