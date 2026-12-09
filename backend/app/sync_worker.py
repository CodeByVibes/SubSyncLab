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
import re
import subprocess
import sys
import time
from pathlib import Path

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


def _utf8_copy(subtitle: str, workdir: str) -> str:
    """suba only reads UTF-8; give it a UTF-8 copy of whatever encoding the file has.

    The request's `encoding` is the *output* encoding the user picked for the
    upstream engines, so it says nothing about the input and is not used here.
    """
    from utils import detect_encoding  # upstream's, so suba reads files like the other engines

    encoding = detect_encoding(subtitle)
    text = Path(subtitle).read_bytes().decode(encoding, errors="replace")
    if encoding.replace("-", "").lower() not in ("utf8", "utf8sig"):
        emit(type="log", line=f"subtitle is {encoding}; converting to UTF-8 for suba")
    # Keep the extension: suba picks its parser (SRT/VTT or ASS) from it.
    out = os.path.join(workdir, "suba-input" + os.path.splitext(subtitle)[1].lower())
    Path(out).write_text(text.removeprefix("\ufeff"), encoding="utf-8")
    return out


# Formats suba reads itself; anything else is converted to SRT by upstream first.
_SUBA_FORMATS = (".srt", ".vtt", ".ass", ".ssa")

# Lines suba prints when it changed more than a plain shift: worth a look in the player.
_SUBA_REVIEW = re.compile(r"cut found|frame-rate conversion|uneven timing|lines for footage|also run at the wrong speed", re.I)


def _suba_reason(lines: list[str]) -> str:
    """Why suba refused: from its last `error:` line, else its last paragraph."""
    start = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].lstrip().startswith("error:")), None)
    if start is None:
        start = len(lines)
        while start and not lines[start - 1].strip():
            start -= 1
        while start and lines[start - 1].strip():
            start -= 1
    text = " ".join(line.strip() for line in lines[start:] if line.strip())
    return text.removeprefix("error:").strip()[:400]


def _run_suba(req: dict) -> dict:
    """Run suba (https://github.com/xy3/suba) as a CLI in its own process.

    It is a separate install because its top-level `main` module would clash
    with upstream's `main` package; it only needs numpy and webrtcvad, which
    upstream already brings along.
    """
    script = Path(req.get("suba_dir") or "/opt/suba") / "main.py"
    if not script.is_file():
        raise RuntimeError(f"suba is not installed (expected {script})")
    started = time.monotonic()
    workdir = os.path.dirname(os.path.abspath(req["output"]))
    from main import cli  # noqa: F401  puts upstream's helper modules on sys.path

    subtitle = req["subtitle"]
    if os.path.splitext(subtitle)[1].lower() not in _SUBA_FORMATS:
        subtitle = _ensure_srt(subtitle, workdir)
    subtitle = _utf8_copy(subtitle, workdir)
    cmd = [sys.executable, str(script), subtitle, req["video"], "-o", req["output"], "--align", "timing"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", cwd=workdir, env={**os.environ, "PYTHONUNBUFFERED": "1"})
    lines: list[str] = []
    assert proc.stdout
    for raw in proc.stdout:
        line = raw.rstrip()
        lines.append(line)
        if line.strip() and not set(line.strip()) <= {"="}:
            emit(type="log", line=line)
    rc = proc.wait()
    elapsed_ms = int((time.monotonic() - started) * 1000)
    ok = rc == 0 and os.path.isfile(req["output"])
    if not ok:
        message = _suba_reason(lines) or f"suba exited with code {rc}"
        return {"type": "result", "ok": False, "message": message, "needs_review": False,
                "elapsed_ms": elapsed_ms, "output": None, "tool": "suba"}
    text = "\n".join(lines)
    offset = re.search(r"SYNC OFFSET:\s*([+-][\d.]+) s", text)
    message = f"shifted by {offset.group(1)} s" if offset else "synced"
    return {"type": "result", "ok": True, "message": message, "needs_review": bool(_SUBA_REVIEW.search(text)),
            "elapsed_ms": elapsed_ms, "output": req["output"], "tool": "suba"}


def run(req: dict) -> dict:
    if req.get("op") != "shift" and req.get("tool") == "suba":
        return _run_suba(req)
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
