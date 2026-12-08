"""The command lines and requests the wrappers produce; nothing here starts VMware."""

import asyncio

import httpx
import pytest

from vmware_mcp import server
from vmware_mcp.client import MEDIA_TYPE, VMwareClient
from vmware_mcp.vmcli import VMCli, _snapshot_uids

SNAPSHOTS = """currentUID: 2
snapshots:
  - displayName: s1
    parentUID: 0
    uid: 1
  - displayName: 'two words'
    parentUID: 1
    uid: 2"""


class Recorder(VMCli):
    def __init__(self, replies=None):
        super().__init__("vmcli")
        self.calls = []
        self.replies = replies or {}

    async def _run(self, vmx_path, module, command, *args):
        self.calls.append([module, command, *args])
        return self.replies.get((module, command), "")


@pytest.mark.parametrize(
    "method, args, expected",
    [
        ("chipset_set_cpu", (2,), ["Chipset", "SetVCpuCount", "2"]),
        ("config_set", ("annotation", "x"), ["ConfigParams", "SetEntry", "annotation", "x"]),
        ("ethernet_set_present", (0, True), ["Ethernet", "SetPresent", "ethernet0", "true"]),
        ("sata_purge", (1,), ["Sata", "Purge", "sata1"]),
        ("power_stop", (), ["Power", "Stop", "-o", "trySoft"]),
        ("power_reset", (True,), ["Power", "Reset", "-o", "hard"]),
        ("mks_screenshot", ("a.png",), ["MKS", "captureScreenshot", "a.png"]),
        ("disk_extend", (2,), ["Disk", "Extend", "scsi0:0", "4194304"]),
        ("guest_copy_from", ("/g", "h", "u", "p"), ["Guest", "copyFrom", "-u", "u", "-p", "p", "/g", "h"]),
    ],
)
def test_vmcli_arguments(method, args, expected):
    cli = Recorder()
    asyncio.run(getattr(cli, method)("a.vmx", *args))
    assert cli.calls == [expected]


def test_snapshot_names_become_uids():
    assert _snapshot_uids(SNAPSHOTS, "two words") == ["2"]
    cli = Recorder({("Snapshot", "query"): SNAPSHOTS})
    asyncio.run(cli.snapshot_delete("a.vmx", "s1", True))
    assert cli.calls[-1] == ["Snapshot", "Delete", "--deleteChildren", "1"]
    with pytest.raises(RuntimeError):
        asyncio.run(cli.snapshot_revert("a.vmx", "missing"))


def test_shared_folders_are_written_to_the_vmx(tmp_path):
    vmx = tmp_path / "a.vmx"
    vmx.write_text('sharedFolder.maxNum = "1"\n')
    cli = Recorder()
    asyncio.run(cli.hgfs_set_host_path(str(vmx), 1, "C:\\share"))
    assert [call[2:] for call in cli.calls] == [
        ["sharedFolder.maxNum", "2"],
        ["sharedFolder1.present", "TRUE"],
        ["sharedFolder1.hostPath", "C:\\share"],
    ]


def test_disk_create_keeps_an_attached_disk(tmp_path):
    vmx = tmp_path / "a.vmx"
    vmx.write_text('scsi0:0.fileName = "system.vmdk"\n')
    cli = Recorder()
    with pytest.raises(RuntimeError, match="already has a disk"):
        asyncio.run(cli.disk_create(str(vmx), 1))
    assert cli.calls == []


@pytest.fixture
def requests(monkeypatch):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    return seen


def test_rest_writes_use_the_vmware_media_type(requests):
    client = VMwareClient()
    asyncio.run(client.create_vm("ID", "copy"))
    asyncio.run(client.change_power_state("ID", "on"))
    clone, power = requests
    assert (clone.url.path, clone.content) == ("/api/vms", b'{"name": "copy", "parentId": "ID"}')
    assert (power.url.query, power.content) == (b"", b"on")
    assert {r.headers["content-type"] for r in requests} == {MEDIA_TYPE}


def test_guest_tools_require_the_login():
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    guest = [tool for name, tool in tools.items() if name.startswith("guest_")]
    assert len(guest) == 10
    assert all({"user", "password"} <= set(tool.inputSchema["required"]) for tool in guest)
    assert tools["template_deploy"].inputSchema["required"] == ["template_path"]


def test_snapshot_clone_makes_the_destination_folder(tmp_path):
    cli = Recorder({("Snapshot", "query"): SNAPSHOTS})
    dest = tmp_path / "new" / "copy.vmx"
    asyncio.run(cli.snapshot_clone("a.vmx", "s1", str(dest)))
    assert dest.parent.is_dir()
    assert cli.calls[-1] == ["Snapshot", "Clone", "--linked", "1", str(dest), "copy"]
