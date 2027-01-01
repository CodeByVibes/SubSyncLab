# SubSyncLab

A web UI for [AutoSubSync](https://github.com/denizsafak/AutoSubSync), in a Docker
container. Point it at your media library, pick a video, and fix an out-of-sync
subtitle with `alass`, `ffsubsync`, `autosubsync`, `lapse` (optionally with
Whisper) or [`suba`](https://github.com/xy3/suba). Upstream is used as a pinned dependency (`assy` on PyPI), not a fork,
so its engines stay exactly as upstream ships them. SubSyncLab is an independent
project and is not affiliated with AutoSubSync.

![SubSyncLab: the media library, the sync options for the selected video and three finished jobs](docs/screenshot.png)

* Reads videos **in place** from a mounted folder. Nothing is uploaded or copied.
* Writes the result next to the video as `Movie.<lang>.srt`. The language tag
  keeps the style of the input (`swe` stays `swe`, `en` stays `en`), as do
  `forced`/`sdh` flags.
* The subtitle it replaces is renamed to `Movie.<lang>.srt.bak` (`.bak2`, ... if
  taken; never overwritten). `.bak` is not a subtitle extension, so Jellyfin and
  Plex ignore it. One click restores the original.
* Built-in player to check a subtitle against the video: jump to the next/previous
  line, nudge the timing live and save it as a shift, and compare the synced
  result with the original. Files the browser cannot play
  (HEVC, AC3, DTS, ...) are converted on the fly with ffmpeg (720p, uses CPU).
* Live progress and logs, cancel, batch queueing, manual millisecond shift.
* Works offline: ffmpeg, lapse and the Whisper model are baked into the image.

## Run it

The image is published to GitHub's container registry (`linux/amd64`). Save
[`docker-compose.example.yml`](docker-compose.example.yml) as `docker-compose.yml`,
set your media folder and `PUID`/`PGID`, then:

```sh
docker compose up -d      # then open http://localhost:8080
```

Pin a version with `ghcr.io/codebyvibes/subsynclab:0.2.1` instead of `latest`.

To build from source instead, clone the repo, swap the commented `build: .` lines
in the compose file, and run `docker compose up -d --build`. `docker-compose.yml`
is git-ignored, so your paths stay local.

Build arguments: `WITH_LAPSE=0` drops the lapse engine (about 32 MB),
`WITH_WHISPER=0` keeps lapse but not Whisper (about 162 MB). The full image is
about 1.1 GB unpacked (a 480 MB download); without lapse and Whisper it is
about 940 MB (325 MB download).

## Similar projects

Subsyncarr also runs
these engines in Docker, and works by watching your library and syncing in the
background. SubSyncLab is the interactive counterpart: you pick a video, preview
the result in a player, nudge the timing and restore the original if you don't
like it.

## Configuration

All settings are environment variables.

| Variable | Default | Meaning |
|---|---|---|
| `PUID`, `PGID` | `1000` | User the app runs as inside the container |
| `SUBSYNCLAB_MEDIA_ROOTS` | `["/media"]` | JSON list of folders the UI may browse. Paths outside are refused, including via symlinks |
| `SUBSYNCLAB_DATA_DIR` | `/data` | Job history, uploaded subtitles, scratch space |
| `SUBSYNCLAB_SUBA_DIR` | `/opt/suba` | Where the suba engine is installed (set in the image; only matters for development) |
| `SUBSYNCLAB_MAX_CONCURRENT_JOBS` | `1` | Parallel syncs (lapse with Whisper is CPU heavy) |
| `SUBSYNCLAB_JOB_TTL_HOURS` | `72` | Finished jobs and leftovers are cleaned up after this |
| `SUBSYNCLAB_LOG_LEVEL` | `INFO` | Log verbosity. Logs go to `docker logs` and to `/data/logs/subsynclab.log` (2 MB x 6 files, rotated). Job output is kept there even after jobs are cleared |
| `SUBSYNCLAB_AUTH_USER`, `SUBSYNCLAB_AUTH_PASSWORD` | unset | Enable HTTP Basic auth (set both). `/api/health` stays open for the healthcheck |

There is no built-in HTTPS. If you expose the app beyond your LAN, put it
behind a reverse proxy with TLS and turn on the basic auth.

## Develop

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r backend/requirements-dev.txt
# suba is a separate install (its `main.py` would clash with upstream's `main` package):
uv pip install --no-deps --target .suba -r backend/requirements-suba.txt && export SUBSYNCLAB_SUBA_DIR=$PWD/.suba
# upstream downloads a 376 MB ffmpeg on first use; use the system one instead:
res=$(.venv/bin/python -c 'import importlib.util as u, pathlib; print(pathlib.Path(u.find_spec("main").origin).parent / "resources")')
mkdir -p $res/ffmpeg-bin && ln -s $(command -v ffmpeg) $res/ffmpeg-bin/ffmpeg && ln -s $(command -v ffprobe) $res/ffmpeg-bin/ffprobe
# the pinned lapse and Whisper (about 162 MB), for their tests (writes into the installed upstream package):
ASSY_ASSETS_DIR=$res .venv/bin/python scripts/prebake_engines.py --whisper

cd backend && SUBSYNCLAB_MEDIA_ROOTS='["/path/to/media"]' ../.venv/bin/python -m uvicorn app.main:create_app --factory --port 8080
cd frontend && npm ci && npm run dev        # proxies /api to :8080
cd backend && ../.venv/bin/python -m pytest # install espeak-ng for the real-engine tests
```

The only module that touches upstream internals is `backend/app/sync_worker.py`.
Each sync runs in its own subprocess, so cancelling kills the whole process tree.

## Keeping up with upstream

Dependabot bumps the pinned `assy` version. CI then runs real engines
(`backend/tests/test_real_sync.py`) against synthetic speech with a known
subtitle offset, so a bump that breaks the adapter or the engines fails before
merge.

lapse and whisper.cpp are not Python packages, so Dependabot does not see them.
They and the Whisper model are pinned by version and checksum in
`scripts/prebake_engines.py`; bump them there by hand and CI checks that the new
release still syncs.

## Releases

Versions follow [Semantic Versioning](https://semver.org/); changes are listed in
[`CHANGELOG.md`](CHANGELOG.md). To cut a release: move the `[Unreleased]` entries
under a new version heading with the date, set `__version__` in
`backend/app/__init__.py`, commit, then tag `vX.Y.Z` and push the tag. The
release workflow publishes the image to GHCR; then create the GitHub Release
from the changelog entry.

## License

GPL-3.0, matching upstream AutoSubSync. See `LICENSE`.
