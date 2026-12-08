"""Run a VMware command line tool."""

import asyncio
import contextlib
import os


async def run_tool(cmd: list[str], stdin_text: str = "") -> tuple[int, str, str]:
    """Return (exit code, stdout, stderr); the tool is killed on timeout or when the call is cancelled."""
    timeout = float(os.getenv("VMWARE_TIMEOUT", "600"))
    # never inherit stdin: it is the MCP pipe, and a VMware tool that prompts on it hangs for good
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE if stdin_text else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(stdin_text.encode() or None), timeout)
    except asyncio.TimeoutError:
        # the command line is left out of the message because it can hold passwords
        raise RuntimeError(f"{os.path.basename(cmd[0])} did not answer within {timeout:g} s") from None
    finally:
        if proc.returncode is None:
            proc.kill()
            # bounded: a child the tool started can keep the pipes open
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(proc.communicate(), 10)
    return proc.returncode, stdout.decode("utf-8", "replace").strip(), stderr.decode("utf-8", "replace").strip()
