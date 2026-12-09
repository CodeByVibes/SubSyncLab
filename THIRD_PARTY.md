# Third-party software

SubSyncLab is licensed GPL-3.0 (see `LICENSE`). It depends on and ships the
following. Everything below is compatible with GPL-3.0; the copyleft pieces are
the reason this project is GPL-3.0 as well.

Audited 2026-12-05 against `assy` 6.7 with `importlib.metadata` and the files
shipped in the Docker image. Re-check when upstream changes.

| Component | License | How it is used |
|---|---|---|
| [AutoSubSync](https://github.com/denizsafak/AutoSubSync) (`assy`) | GPL-3.0-or-later | Imported as a library by `backend/app/sync_worker.py` |
| PyQt6 / PyQt6-Qt6 | GPL-3.0-only / LGPL-3.0 | Transitive dependency of `assy`; no GUI is started. The image ships it trimmed to QtCore (files deleted, nothing modified) |
| auditok | GPL-3.0 | Transitive dependency of `assy` |
| [lapse](https://github.com/Schwponaco-org/lapse) | GPL-3.0 | Engine binary downloaded at image build time |
| [suba](https://github.com/xy3/suba) | Apache-2.0 | Engine, run as a separate CLI process from its own pinned install (`/opt/suba`); without PyAV and without its optional Whisper |
| [alass](https://github.com/kaegi/alass) | GPL-3.0 | Engine binary shipped inside `assy` |
| ffmpeg (Debian build, `--enable-gpl`) | GPL-2.0-or-later | Separate executable called as a subprocess |
| [ffsubsync](https://github.com/smacke/ffsubsync) | MIT | Engine, Python dependency of `assy` |
| autosubsync | MIT | Engine, Python dependency of `assy` |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and the `ggml-base` model | MIT | Optional speech filter for lapse, downloaded at image build time |
| faust-cchardet | MPL-1.1 / GPL-2.0+ / LGPL-2.1+ (choose one) | Transitive dependency of `assy` |
| onnxruntime, webrtcvad-wheels | MIT | Transitive dependencies of `assy` |
| FastAPI, Starlette, Pydantic, uvicorn | MIT / BSD-3-Clause | Web server |
| Svelte, Vite, Tailwind CSS | MIT | Web UI (build time) |

The Docker image is a combined distribution of the above. Source for this
project is in this repository; source for each component is available from the
links above (ffmpeg from the Debian source package for the version in the image).
