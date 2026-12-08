import asyncio
import subprocess
import sys
import time

import psutil

from app.engine import EngineProcess


def test_cancel_kills_descendants_even_in_other_sessions():
    """Upstream starts its tools in their own sessions; cancel must still reach them."""
    child_code = (
        "import subprocess, sys, time;"
        "p = subprocess.Popen(['sleep', '60'], start_new_session=True);"
        "print(p.pid, flush=True); time.sleep(60)"
    )

    async def scenario():
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", child_code, stdout=asyncio.subprocess.PIPE, start_new_session=True)
        grandchild = int((await proc.stdout.readline()).decode())
        handle = EngineProcess()
        handle.proc = proc
        handle.cancel()
        await proc.wait()
        return grandchild

    grandchild = asyncio.run(scenario())
    deadline = time.monotonic() + 3
    while psutil.pid_exists(grandchild) and time.monotonic() < deadline:
        try:
            if psutil.Process(grandchild).status() == psutil.STATUS_ZOMBIE:
                break
        except psutil.NoSuchProcess:
            break
        time.sleep(0.05)
    alive = psutil.pid_exists(grandchild) and psutil.Process(grandchild).status() != psutil.STATUS_ZOMBIE
    assert not alive
    assert EngineProcess().cancelled is False
