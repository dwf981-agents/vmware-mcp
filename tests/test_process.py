"""How the VMware tools are started; a Python child stands in for them."""

import asyncio
import sys

import pytest

from vmware_mcp import vmcli, vmrun
from vmware_mcp.process import run_tool

ECHO_STDIN = [sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"]


def test_stdin_is_closed():
    assert asyncio.run(run_tool(ECHO_STDIN)) == (0, "''", "")


def test_silent_tool_is_stopped_without_showing_its_arguments(monkeypatch):
    monkeypatch.setenv("VMWARE_TIMEOUT", "0.5")
    with pytest.raises(RuntimeError) as error:
        asyncio.run(run_tool([sys.executable, "-c", "import time; time.sleep(60)", "secret"]))
    assert "did not answer" in str(error.value) and "secret" not in str(error.value)


@pytest.fixture
def started(monkeypatch):
    seen = []

    async def fake(cmd):
        seen.append(cmd)
        return 0, "", ""

    monkeypatch.setattr(vmrun, "run_tool", fake)
    monkeypatch.setattr(vmcli, "run_tool", fake)
    return seen


def test_vm_password_goes_to_vmrun_only(started, monkeypatch):
    monkeypatch.setenv("VMWARE_VM_PASSWORD", "pw")
    asyncio.run(vmrun.VMRun("vmrun").pause("a.vmx"))
    asyncio.run(vmcli.VMCli("vmcli").power_stop("a.vmx"))
    assert started[0] == ["vmrun", "-T", "ws", "-vp", "pw", "pause", "a.vmx"]
    assert "pw" not in started[1]


def test_without_a_vm_password_nothing_is_added(started, monkeypatch):
    monkeypatch.delenv("VMWARE_VM_PASSWORD", raising=False)
    asyncio.run(vmrun.VMRun("vmrun").pause("a.vmx"))
    assert started == [["vmrun", "-T", "ws", "pause", "a.vmx"]]
