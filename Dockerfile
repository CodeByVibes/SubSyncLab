# syntax=docker/dockerfile:1.7

# ---- 1. Web UI ---------------------------------------------------------
FROM node:25-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. Python environment (needs a compiler for native wheels) -----------
FROM python:3.12-slim-trixie AS pyenv
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt
# suba is installed on its own: its top-level `main.py` would clash with
# upstream's `main` package. It only needs numpy and webrtcvad (already here via
# upstream), so no dependencies and no PyAV (127 MB; suba falls back to ffmpeg).
COPY backend/requirements-suba.txt /tmp/requirements-suba.txt
RUN pip install --no-deps --target /opt/suba -r /tmp/requirements-suba.txt
# Upstream pulls in all of PyQt6 for its GUI; the sync path only needs QtCore.
# Trimmed here (not in the runtime stage) so the files never enter a layer.
COPY scripts/prune_pyqt6.py /tmp/prune_pyqt6.py
RUN python /tmp/prune_pyqt6.py && rm /tmp/prune_pyqt6.py
# Build tooling is not needed at runtime (upstream ships a pkg_resources shim).
RUN pip uninstall -y pip setuptools

# ---- 3. Runtime -------------------------------------------------------------
FROM python:3.12-slim-trixie AS runtime

# Engine extras baked in so the container works offline:
#   WITH_LAPSE=1    the lapse engine (~32 MB)
#   WITH_WHISPER=1  Whisper speech filtering for lapse (~162 MB more)
ARG WITH_LAPSE=1
ARG WITH_WHISPER=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tini ca-certificates libstdc++6 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=pyenv /opt/venv /opt/venv
COPY --from=pyenv /opt/suba /opt/suba
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# Upstream downloads a 376 MB static ffmpeg on first use unless ffmpeg/ffprobe
# exist in its resources/ffmpeg-bin; point it at the system ones instead.
RUN set -eu; \
    res="$(python -c 'import importlib.util as u, pathlib; print(pathlib.Path(u.find_spec("main").origin).parent / "resources")')"; \
    mkdir -p "$res/ffmpeg-bin"; \
    ln -s "$(command -v ffmpeg)" "$res/ffmpeg-bin/ffmpeg"; \
    ln -s "$(command -v ffprobe)" "$res/ffmpeg-bin/ffprobe"

COPY scripts/prebake_engines.py /tmp/prebake_engines.py
RUN set -eu; \
    if [ "$WITH_LAPSE" = "1" ]; then \
        python /tmp/prebake_engines.py $([ "$WITH_WHISPER" = "1" ] && echo --whisper); \
    fi; \
    rm /tmp/prebake_engines.py

WORKDIR /app
COPY backend/app ./app
COPY --from=ui /ui/dist ./static
# Licence texts and the third-party audit ship inside the image.
COPY LICENSE THIRD_PARTY.md /usr/share/doc/subsynclab/
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ENV ASSY_ASSETS_DIR=/opt/assy-assets \
    SUBSYNCLAB_MEDIA_ROOTS='["/media"]' \
    SUBSYNCLAB_DATA_DIR=/data \
    SUBSYNCLAB_SUBA_DIR=/opt/suba \
    SUBSYNCLAB_STATIC_DIR=/app/static \
    SUBSYNCLAB_PORT=8080 \
    HOME=/data/home \
    XDG_CONFIG_HOME=/data/home/.config \
    XDG_DATA_HOME=/data/home/.local/share \
    XDG_CACHE_HOME=/data/home/.cache \
    QT_QPA_PLATFORM=offscreen \
    PUID=1000 PGID=1000

# org.opencontainers.image.source (and version/revision) are added by the
# release workflow, which knows the repository URL.
LABEL org.opencontainers.image.title="SubSyncLab" \
      org.opencontainers.image.description="Web UI for AutoSubSync: sync subtitles for a mounted media library, with a built-in player" \
      org.opencontainers.image.licenses="GPL-3.0-only" \
      org.opencontainers.image.base.name="docker.io/library/python:3.12-slim-trixie"

VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"

ENTRYPOINT ["tini", "--", "entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
