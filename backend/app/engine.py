"""Runs `app.sync_worker` as a subprocess and relays its events."""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

import psutil

BACKEND_ROOT = Path(__file__).resolve().parents[1]

EventHandler = Callable[[dict[str, Any]], None]


class EngineProcess:
    """Handle that lets the runner cancel a running worker."""

    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.cancelled = False

    def cancel(self) -> None:
        """Kill the worker and every process below it.

        Upstream starts its engines (lapse, whisper-cli, ...) in sessions of
        their own, so signalling the worker's process group is not enough;
        walk the process tree instead.
        """
        self.cancelled = True
        if not self.proc or self.proc.returncode is not None:
            return
        victims: list[psutil.Process] = []
        try:
            root = psutil.Process(self.proc.pid)
            victims = root.children(recursive=True) + [root]
        except psutil.NoSuchProcess:
            return
        for p in victims:
            try:
                p.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(victims, timeout=3)
        for p in alive:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass


async def run_engine(request: dict[str, Any], on_event: EventHandler,
                     handle: EngineProcess) -> dict[str, Any]:
    """Run one sync. Always returns a result dict (never raises for sync failures)."""
    failure = {"type": "result", "ok": False, "needs_review": False, "elapsed_ms": 0,
               "output": None, "tool": None}
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.sync_worker",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, cwd=BACKEND_ROOT, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"}, limit=4 * 1024 * 1024,
    )
    handle.proc = proc
    if handle.cancelled:  # cancelled while spawning
        handle.cancel()
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(json.dumps(request).encode())
    proc.stdin.close()

    stderr_tail: list[str] = []

    async def drain_stderr() -> None:
        async for raw in proc.stderr:  # type: ignore[union-attr]
            stderr_tail.append(raw.decode(errors="replace").rstrip())
            del stderr_tail[:-30]

    stderr_task = asyncio.create_task(drain_stderr())
    result: dict[str, Any] | None = None
    async for raw in proc.stdout:
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if event.get("type") == "result":
            result = event
        else:
            on_event(event)
    await proc.wait()
    await stderr_task

    if handle.cancelled:
        return {**failure, "message": "cancelled", "cancelled": True}
    if result is None:
        tail = " | ".join(stderr_tail[-5:])
        return {**failure, "message": f"worker exited with code {proc.returncode} without a result: {tail}"}
    return result
