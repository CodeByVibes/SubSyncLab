# Changelog

All notable changes to SubSyncLab are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Versioning notes: the public interface is the Docker image, its environment
variables (`SUBSYNCLAB_*`), the mounted `/data` layout and the HTTP API. A change
that breaks any of these is a major bump (a minor bump while the version is
below 1.0.0). Bumps of the pinned upstream `assy` package are patch or minor,
depending on whether they change behaviour.

## [Unreleased]

### Changed
- whisper.cpp (1.9.6, build b5907) and the `ggml-base` model are now pinned by
  version and checksum, and covered by a real-engine test. Builds used to take
  the newest of both.

## [0.2.1] - 2027-01-01

### Changed
- lapse 2.6.1, now pinned by version and checksum and covered by the real-engine
  tests. Builds used to take whatever release was newest.
- suba 0.8.4: synced `.ass` subtitles keep their styles.
- Updated web server and web UI dependencies.

## [0.2.0] - 2026-12-09

### Added
- [suba](https://github.com/xy3/suba) as a fifth sync engine. It aligns on when
  people speak, so it works across languages, and handles frame-rate drift, cut
  scenes and ad breaks; it refuses instead of guessing when it is not sure. It
  runs timing-only (no Whisper, no PyAV), adds under 1 MB to the image, and is
  pinned in `backend/requirements-suba.txt`.

### Changed
- The image and CI now run on Python 3.12 (suba requires it).
- Redesigned web UI: neutral greys with a subtitle-yellow accent instead of
  the default purple, a top bar, line icons instead of emoji, and the jobs as
  one list. The player's play/pause and close buttons are icons.

### Removed
- The player's 10–90 % jump buttons; the seek slider covers this.

### Fixed
- The player's seek slider can be dragged while the video plays, and the
  keyboard shortcuts keep working after using it.

## [0.1.1] - 2026-12-09

### Changed
- Image is about 240 MB smaller unpacked (about 90 MB smaller to download):
  PyQt6, which upstream `assy` pulls in for its GUI, is trimmed to QtCore, the
  only part the sync path uses, and `pip` and `setuptools` are removed from the
  runtime image. CI runs the real-engine tests against the same trimmed install.
- README documents the published image, similar projects and the release
  process; added this changelog.

## [0.1.0] - 2026-12-08

First public release.

### Added
- Web UI for [AutoSubSync](https://github.com/denizsafak/AutoSubSync), using the
  pinned `assy` package from PyPI rather than a fork.
- Sync with `alass`, `ffsubsync`, `autosubsync` and `lapse` (optionally with
  Whisper), plus a manual millisecond shift.
- Library browsing and search under the configured media roots; videos are read
  in place and paths outside the roots are refused, including via symlinks.
- Output written next to the video, keeping the language tag style and
  `forced`/`sdh` flags of the input. The replaced subtitle is kept as `.bak`
  (`.bak2`, ... if taken) with one-click restore.
- Subtitle upload for use as sync input.
- Job queue with live progress and logs over SSE, cancel, batch queueing, and
  "Clear finished" for the job list.
- Built-in player to check a subtitle against the video: line and percentage
  jumps, live nudge saved as a shift, and comparison of synced and original
  tracks, including uploaded subtitles. Formats browsers cannot play are
  transcoded with ffmpeg (720p).
- Persistent rotating log file at `/data/logs/subsynclab.log` and a "Download
  log" link; `SUBSYNCLAB_LOG_LEVEL` setting.
- Optional HTTP Basic auth (`SUBSYNCLAB_AUTH_USER`, `SUBSYNCLAB_AUTH_PASSWORD`).
- Offline-ready `linux/amd64` image with ffmpeg, lapse and the Whisper model baked
  in, published to `ghcr.io/codebyvibes/subsynclab`, with OCI source and licence
  labels.
- `docker-compose.example.yml`, CI with real-engine sync tests, and Dependabot
  for the upstream pin and other dependencies.

[Unreleased]: https://github.com/CodeByVibes/SubSyncLab/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/CodeByVibes/SubSyncLab/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/CodeByVibes/SubSyncLab/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/CodeByVibes/SubSyncLab/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/CodeByVibes/SubSyncLab/releases/tag/v0.1.0
