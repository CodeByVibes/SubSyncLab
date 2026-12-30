# AGENTS.md

Guidance for AI coding agents working on SubSyncLab. Humans: see `README.md`.

## What this is

SubSyncLab is a web UI in a Docker image around
[AutoSubSync](https://github.com/denizsafak/AutoSubSync). Upstream is consumed as
a **pinned PyPI dependency (`assy`), never forked or vendored**, so its engines stay
exactly as upstream ships them. Public repo: https://github.com/CodeByVibes/SubSyncLab
(GPL-3.0). Image: `ghcr.io/codebyvibes/subsynclab` (`linux/amd64`).

## Layout

- `backend/app/`: FastAPI app (`main.py`, `service.py`, `jobs.py`, `runner.py`,
  `engine.py`, `library.py`, `media.py`, `outputs.py`, `logs.py`, `auth.py`, `db.py`,
  `config.py`).
- `backend/app/sync_worker.py`: **the only module that touches upstream's `main.cli`
  internals.** It runs ONE sync per subprocess (JSON request on stdin, JSON-line
  events on stdout), so upstream's global state is isolated and cancel is a
  process-group kill. Keep it that way: an upstream change should break one file.
- `backend/tests/`: pytest. `test_real_sync.py` runs real engines against synthetic
  speech (needs `espeak-ng` and `ffmpeg`) and gates every `assy` bump.
- `frontend/`: Svelte + Vite + TypeScript, built into the image.
- `scripts/prune_pyqt6.py`: trims PyQt6 to QtCore (used by the Dockerfile and CI).
  `scripts/prebake_engines.py`: bakes lapse and the Whisper model into the image.
- `Dockerfile`, `docker-compose.example.yml`, `.github/workflows/` (`ci.yml`,
  `release.yml`), `.github/dependabot.yml`.

## Commands

```sh
# Setup (see README "Develop" for the system-ffmpeg symlink upstream needs)
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r backend/requirements-dev.txt
uv pip install --no-deps --target .suba -r backend/requirements-suba.txt && export SUBSYNCLAB_SUBA_DIR=$PWD/.suba
.venv/bin/python scripts/prune_pyqt6.py          # test against the trimmed PyQt6, like CI

cd backend && ../.venv/bin/python -m pytest      # real-engine tests skip without espeak-ng
cd frontend && npm ci && npm run check && npm run build
docker build -t subsynclab:dev .                 # --build-arg WITH_LAPSE=0 WITH_WHISPER=0 for a slim build
```

Local real-engine tests skip without `espeak-ng`; the container run and CI cover them.

## Rules that are easy to get wrong

- **Never edit upstream's code or install it patched.** Pin and test instead.
- **Videos are read in place; paths outside the configured media roots are refused,
  including via symlinks.** Do not weaken the path checks.
- **Never overwrite a user's subtitle.** The replaced file becomes `.bak` (`.bak2`,
  ... if taken), with one-click restore.
- **suba is installed on its own (`pip install --no-deps --target /opt/suba`), never into the main venv:
  its top-level `main.py` clashes with upstream's `main` package. It runs as a separate CLI
  process from `sync_worker.py` (`_run_suba`), timing-only, without PyAV and Whisper.
- **lapse is pinned** by version and SHA-256 in `scripts/prebake_engines.py`, which
  the image build and CI both run. Dependabot does not see it; bump it by hand.
- **PyQt6 trimming happens in the Dockerfile `pyenv` stage.** Pruning in the runtime
  stage does not shrink the layers. `prune_pyqt6.py` exits non-zero if the trimmed
  package stops importing; treat that as a signal, not something to bypass.
- **Image size:** on this host (containerd store) `docker image inspect .Size`
  double-counts. Unpacked size is the sum of `docker history` layer sizes; download
  size is roughly `docker save | gzip -6 | wc -c`.
- Don't use `pkill -f` with a pattern that appears in your own command line; it kills
  your shell. Use `docker kill` or stop the task.
- Keep personal paths, media locations and the user's `docker-compose.yml` out of
  commits (`docker-compose.yml` and `assydocker-data/` are git-ignored).

## Git, releases, versioning

- **Conventional Commits** (`feat:`, `fix:`, `build:`, `docs:`, `chore(release):`...).
- **Commit, push, tag and publish only when the maintainer asks.** Approval for one
  does not carry over to the next.
- **SemVer** with Keep a Changelog (`CHANGELOG.md`). The public interface is the
  image, the `SUBSYNCLAB_*` environment variables, the `/data` layout and the HTTP
  API; breaking any of them is a major bump (minor while below 1.0.0).
- Release steps are in the README "Releases" section: move `[Unreleased]` entries
  under a dated version, bump `__version__` in `backend/app/__init__.py`, commit,
  tag `vX.Y.Z`, push the tag (the workflow publishes to GHCR), then create the
  GitHub Release from the changelog entry.
- Dependabot bumps `assy` and other dependencies; CI decides whether a bump merges.
- Third-party components and licences are listed in `THIRD_PARTY.md`; update it when
  adding or removing one.

## Task tracking

Work is tracked in Plane, project "ASSYDocker" (identifier `ASSYDOCKER`). Open
items are in Backlog; check there before starting something new.
