"""Subprocess entry point that runs ONE upstream sync.

This is the only module that touches upstream's (private) `main.cli`
internals, so an upstream change breaks exactly one file. It runs in its own
process so that upstream's global state, sys.path edits and tool subprocesses
are isolated, and so cancelling is a plain process-group kill.

Protocol: one JSON request on stdin; JSON-line events on stdout:
  {"type": "log", "line": "..."}
  {"type": "progress", "value": 0..100}
  {"type": "result", "ok": bool, "message": str, "needs_review": bool,
   "elapsed_ms": int, "output": str | null, "tool": str | null}
Anything upstream prints itself is captured and never reaches the event stream.
"""

import io
import json
import logging
import os
import sys

_events = sys.stdout
sys.stdout = io.StringIO()


def emit(**event) -> None:
    _events.write(json.dumps(event, ensure_ascii=False) + "\n")
    _events.flush()


class _EmitHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            emit(type="log", line=self.format(record))
        except Exception:
            pass


def _callbacks():
    from sync_core import SyncCallbacks  # importable once main.cli put main/ on sys.path

    return SyncCallbacks(
        on_log=lambda msg, color=None: msg and emit(type="log", line=str(msg)),
        on_progress=lambda pct: emit(type="progress", value=float(pct)),
        on_subprocess_line=lambda line, overwrite: (not overwrite) and line and emit(type="log", line=str(line)),
        on_error=lambda msg: emit(type="log", line=f"ERROR: {msg}"),
    )


def _config(req: dict) -> dict:
    """User config overrides, restricted to the engines' own option keys."""
    from constants import DEFAULT_OPTIONS

    allowed = ("ffsubsync_", "alass_", "lapse_", "autosubsync_")
    cfg = {}
    for key, value in (req.get("config") or {}).items():
        if key.startswith(allowed) and key in DEFAULT_OPTIONS:
            cfg[key] = value
        else:
            emit(type="log", line=f"ignoring unsupported config key {key!r}")
    return cfg


def _ensure_srt(subtitle: str, workdir: str) -> str:
    if os.path.splitext(subtitle)[1].lower() == ".srt":
        return subtitle
    from subtitle_converter import convert_to_srt

    converted, messages = convert_to_srt(subtitle, workdir)
    for m in messages:
        emit(type="log", line=str(m))
    if not converted:
        raise RuntimeError(f"could not convert {os.path.basename(subtitle)} to srt")
    return converted


def run(req: dict) -> dict:
    from main import cli  # also puts upstream's main/ dir on sys.path

    logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=[_EmitHandler()], force=True)
    cli._build_callbacks = lambda json_mode, prefix="": _callbacks()

    workdir = os.path.dirname(os.path.abspath(req["output"]))
    config_file = os.path.join(workdir, "upstream-config.json")
    with open(config_file, "w", encoding="utf-8") as f:
        json.dump(_config(req), f)

    subtitle = _ensure_srt(req["subtitle"], workdir)
    argv = ["--config-file", config_file]
    if req["op"] == "shift":
        argv += ["shift", subtitle, str(int(req["shift_ms"])), "-o", req["output"], "--json"]
    else:
        argv += ["sync", req["video"], subtitle, "-o", req["output"], "-t", req["tool"], "--json"]
        if req.get("encoding"):
            argv += ["--encoding", req["encoding"]]
        if req.get("embedded_subtitles") is True:
            argv.append("--embedded-subtitles")
        elif req.get("embedded_subtitles") is False:
            argv.append("--no-embedded-subtitles")

    args = cli.build_parser().parse_args(argv)
    rc = args.handler(args)

    captured = sys.stdout.getvalue().strip().splitlines()
    result = {}
    for line in reversed(captured):
        try:
            result = json.loads(line)
            break
        except ValueError:
            continue
    ok = bool(result.get("ok", rc == 0)) and rc == 0 and os.path.isfile(req["output"])
    return {
        "type": "result",
        "ok": ok,
        "message": str(result.get("message") or ("ok" if ok else f"upstream exited with code {rc}")),
        "needs_review": bool(result.get("needs_review", False)),
        "elapsed_ms": int(result.get("elapsed_ms") or 0),
        "output": req["output"] if ok else None,
        "tool": result.get("tool"),
    }


def main() -> int:
    try:
        req = json.load(sys.stdin)
        emit(**run(req))
        return 0
    except SystemExit as e:  # argparse errors
        emit(type="result", ok=False, message=f"invalid arguments (exit {e.code})",
             needs_review=False, elapsed_ms=0, output=None, tool=None)
    except Exception as e:  # noqa: BLE001
        emit(type="result", ok=False, message=f"{type(e).__name__}: {e}",
             needs_review=False, elapsed_ms=0, output=None, tool=None)
    return 1


if __name__ == "__main__":
    sys.exit(main())
