"""VMware vmcli command line wrapper."""

import os
import re
from pathlib import Path

from .process import run_tool

SECTORS_PER_GB = 2 * 1024 * 1024


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _vmx_keys(vmx_path: str) -> dict[str, str]:
    """The settings of a .vmx file, with lower-case keys."""
    text = Path(vmx_path).read_text(encoding="utf-8", errors="replace")
    return {key.lower(): value for key, value in re.findall(r'^\s*([^\s=]+)\s*=\s*"(.*)"\s*$', text, re.M)}


def _snapshot_uids(query_output: str, name: str) -> list[str]:
    uids = []
    for block in re.split(r"^\s*- ", query_output, flags=re.M)[1:]:
        display = re.search(r"displayName:\s*(.*?)\s*$", block, re.M)
        uid = re.search(r"\buid:\s*(\d+)", block)
        if not display or not uid:
            continue
        value = display.group(1)
        if len(value) > 1 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        if value == name:
            uids.append(uid.group(1))
    return uids


class VMCli:
    """Wrapper for vmcli command line tool."""

    def __init__(self, vmcli_path: str | None = None):
        self.vmcli_path = vmcli_path or os.getenv(
            "VMCLI_PATH",
            r"C:\Program Files (x86)\VMware\VMware Workstation\vmcli.exe"
        )

    async def _run(self, vmx_path: str | None, module: str, command: str, *args: str) -> str:
        cmd = [self.vmcli_path]
        if vmx_path:
            cmd.append(vmx_path)
        cmd.extend([module, command])
        cmd.extend(args)

        # vmcli has no password option: it asks on stdin for an encrypted VM and ignores it otherwise
        password = os.getenv("VMWARE_VM_PASSWORD")
        code, stdout, stderr = await run_tool(cmd, f"{password}\n" if password else "")

        if code != 0:
            error_msg = stderr or stdout
            if "password from stdin" in error_msg:
                error_msg = "the VM is encrypted: set VMWARE_VM_PASSWORD to its password, or use the vmrun_* tools"
            raise RuntimeError(f"vmcli failed: {error_msg}")

        return stdout

    # === Snapshot ===
    async def snapshot_list(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Snapshot", "query")

    async def _snapshot_uid(self, vmx_path: str, name: str) -> str:
        uids = _snapshot_uids(await self.snapshot_list(vmx_path), name)
        if len(uids) != 1:
            raise RuntimeError(f"{len(uids)} snapshots are named '{name}', need exactly one")
        return uids[0]

    async def snapshot_take(self, vmx_path: str, name: str) -> str:
        return await self._run(vmx_path, "Snapshot", "Take", name)

    async def snapshot_revert(self, vmx_path: str, name: str) -> str:
        return await self._run(vmx_path, "Snapshot", "Revert", await self._snapshot_uid(vmx_path, name))

    async def snapshot_delete(self, vmx_path: str, name: str, delete_children: bool = False) -> str:
        flags = ["--deleteChildren"] if delete_children else []
        return await self._run(vmx_path, "Snapshot", "Delete", *flags, await self._snapshot_uid(vmx_path, name))

    async def snapshot_clone(self, vmx_path: str, snapshot_name: str, dest_path: str, clone_type: str = "linked") -> str:
        flags = ["--linked"] if clone_type == "linked" else []
        uid = await self._snapshot_uid(vmx_path, snapshot_name)
        # vmcli does not create the destination folder.
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        return await self._run(vmx_path, "Snapshot", "Clone", *flags, uid, dest_path, Path(dest_path).stem)

    # === Guest Operations ===
    async def _guest(self, vmx_path: str, command: str, user: str, password: str, *args: str) -> str:
        return await self._run(vmx_path, "Guest", command, "-u", user, "-p", password, *args)

    async def guest_run(self, vmx_path: str, program: str, args: str = "", user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "run", user, password, program, *([args] if args else []))

    async def guest_ps(self, vmx_path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "ps", user, password)

    async def guest_kill(self, vmx_path: str, pid: int, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "kill", user, password, str(pid))

    async def guest_ls(self, vmx_path: str, path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "ls", user, password, path)

    async def guest_mkdir(self, vmx_path: str, path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "mkdir", user, password, path)

    async def guest_rm(self, vmx_path: str, path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "rm", user, password, path)

    async def guest_rmdir(self, vmx_path: str, path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "rmdir", user, password, path)

    async def guest_copy_to(self, vmx_path: str, host_path: str, guest_path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "copyTo", user, password, host_path, guest_path)

    async def guest_copy_from(self, vmx_path: str, guest_path: str, host_path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "copyFrom", user, password, guest_path, host_path)

    async def guest_env(self, vmx_path: str, user: str = "", password: str = "") -> str:
        return await self._guest(vmx_path, "env", user, password)

    # === MKS (Mouse, Keyboard, Screen) ===
    async def mks_screenshot(self, vmx_path: str, output_path: str) -> str:
        return await self._run(vmx_path, "MKS", "captureScreenshot", output_path)

    async def mks_send_key(self, vmx_path: str, key_sequence: str) -> str:
        return await self._run(vmx_path, "MKS", "sendKeySequence", key_sequence)

    async def mks_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "MKS", "query")

    # === Chipset (CPU/Memory) ===
    async def chipset_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Chipset", "query")

    async def chipset_set_cpu(self, vmx_path: str, count: int) -> str:
        return await self._run(vmx_path, "Chipset", "SetVCpuCount", str(count))

    async def chipset_set_memory(self, vmx_path: str, size_mb: int) -> str:
        return await self._run(vmx_path, "Chipset", "SetMemSize", str(size_mb))

    async def chipset_set_cores_per_socket(self, vmx_path: str, cores: int) -> str:
        return await self._run(vmx_path, "Chipset", "SetCoresPerSocket", str(cores))

    # === Tools ===
    async def tools_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Tools", "Query")

    async def tools_install(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Tools", "Install")

    async def tools_upgrade(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Tools", "Upgrade")

    # === VMTemplate ===
    async def template_create(self, vmx_path: str, template_path: str, name: str) -> str:
        return await self._run(vmx_path, "VMTemplate", "Create", "-p", template_path, "-n", name)

    async def template_deploy(self, template_path: str) -> str:
        return await self._run(None, "VMTemplate", "Deploy", "-p", template_path)

    # === Disk ===
    async def disk_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Disk", "query")

    async def disk_create(self, vmx_path: str, size_gb: int, disk_type: str = "scsi", adapter: int = 0, device: int = 0) -> str:
        """Create a growable disk next to the .vmx and attach it at <disk_type><adapter>:<device>."""
        controller = f"{disk_type}{adapter}"
        label = f"{controller}:{device}"
        keys = _vmx_keys(vmx_path)
        if f"{label}.filename" in keys:
            raise RuntimeError(f"{label} already has a disk: {keys[f'{label}.filename']}")
        vmx = Path(vmx_path)
        disk = vmx.with_name(f"{vmx.stem}-{controller}-{device}.vmdk")
        if disk.exists():
            raise RuntimeError(f"disk file already exists: {disk}")

        buslogic = "ide" if disk_type == "ide" else "lsilogic"
        await self._run(vmx_path, "Disk", "Create", "-f", str(disk), "-a", buslogic, "-s", f"{size_gb}GB", "-t", "0")
        if disk_type != "ide":
            await self.config_set(vmx_path, f"{controller}.present", "TRUE")
            if disk_type == "scsi" and f"{controller}.virtualdev" not in keys:
                await self.config_set(vmx_path, f"{controller}.virtualDev", "lsilogic")
        await self._run(vmx_path, "Disk", "SetBackingInfo", label, "disk", str(disk), "false")
        await self._run(vmx_path, "Disk", "SetPresent", label, "true")
        return f"created {disk} at {label}"

    async def disk_extend(self, vmx_path: str, new_size_gb: int, adapter: int = 0, device: int = 0, disk_type: str = "scsi") -> str:
        label = f"{disk_type}{adapter}:{device}"
        return await self._run(vmx_path, "Disk", "Extend", label, str(new_size_gb * SECTORS_PER_GB))

    # === VM ===
    async def vm_create(self, name: str, dest_dir: str, guest_os: str) -> str:
        return await self._run(None, "VM", "Create", "-n", name, "-d", dest_dir, "-c", guest_os)

    # === ConfigParams ===
    async def config_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "ConfigParams", "query")

    async def config_set(self, vmx_path: str, key: str, value: str) -> str:
        return await self._run(vmx_path, "ConfigParams", "SetEntry", key, value)

    # === Power ===
    async def power_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Power", "query")

    async def power_start(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Power", "Start")

    async def power_stop(self, vmx_path: str, hard: bool = False) -> str:
        return await self._run(vmx_path, "Power", "Stop", "-o", "hard" if hard else "trySoft")

    async def power_pause(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Power", "Pause")

    async def power_unpause(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Power", "Unpause")

    async def power_reset(self, vmx_path: str, hard: bool = False) -> str:
        return await self._run(vmx_path, "Power", "Reset", "-o", "hard" if hard else "trySoft")

    async def power_suspend(self, vmx_path: str, hard: bool = False) -> str:
        return await self._run(vmx_path, "Power", "Suspend", "-o", "hard" if hard else "trySoft")

    # === Ethernet ===
    async def ethernet_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Ethernet", "query")

    async def _ethernet(self, vmx_path: str, command: str, index: int, *args: str) -> str:
        return await self._run(vmx_path, "Ethernet", command, f"ethernet{index}", *args)

    async def ethernet_set_connection_type(self, vmx_path: str, index: int, conn_type: str) -> str:
        return await self._ethernet(vmx_path, "SetConnectionType", index, conn_type)

    async def ethernet_set_present(self, vmx_path: str, index: int, present: bool) -> str:
        return await self._ethernet(vmx_path, "SetPresent", index, _bool(present))

    async def ethernet_set_start_connected(self, vmx_path: str, index: int, connected: bool) -> str:
        return await self._ethernet(vmx_path, "SetStartConnected", index, _bool(connected))

    async def ethernet_set_virtual_device(self, vmx_path: str, index: int, device: str) -> str:
        return await self._ethernet(vmx_path, "SetVirtualDevice", index, device)

    async def ethernet_set_network_name(self, vmx_path: str, index: int, name: str) -> str:
        return await self._ethernet(vmx_path, "SetNetworkName", index, name)

    async def ethernet_purge(self, vmx_path: str, index: int) -> str:
        return await self._ethernet(vmx_path, "Purge", index)

    # === HGFS (Shared Folders) ===
    async def hgfs_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "HGFS", "query")

    # vmcli's HGFS Set* commands parse the share label as a boolean and change nothing,
    # so the shared folder settings are written as .vmx entries.
    async def _hgfs_set(self, vmx_path: str, index: int, key: str, value: str) -> str:
        share = f"sharedFolder{index}"
        count = int(_vmx_keys(vmx_path).get("sharedfolder.maxnum", "0"))
        if index >= count:
            await self.config_set(vmx_path, "sharedFolder.maxNum", str(index + 1))
        await self.config_set(vmx_path, f"{share}.present", "TRUE")
        return await self.config_set(vmx_path, f"{share}.{key}", value)

    async def hgfs_set_enabled(self, vmx_path: str, index: int, enabled: bool) -> str:
        return await self._hgfs_set(vmx_path, index, "enabled", _bool(enabled).upper())

    async def hgfs_set_host_path(self, vmx_path: str, index: int, path: str) -> str:
        return await self._hgfs_set(vmx_path, index, "hostPath", path)

    async def hgfs_set_guest_name(self, vmx_path: str, index: int, name: str) -> str:
        return await self._hgfs_set(vmx_path, index, "guestName", name)

    async def hgfs_set_present(self, vmx_path: str, index: int, present: bool) -> str:
        return await self._hgfs_set(vmx_path, index, "present", _bool(present).upper())

    async def hgfs_set_read_access(self, vmx_path: str, index: int, read: bool) -> str:
        return await self._hgfs_set(vmx_path, index, "readAccess", _bool(read).upper())

    async def hgfs_set_write_access(self, vmx_path: str, index: int, write: bool) -> str:
        return await self._hgfs_set(vmx_path, index, "writeAccess", _bool(write).upper())

    # === Serial ===
    async def serial_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Serial", "Query")

    async def serial_set_present(self, vmx_path: str, index: int, present: bool) -> str:
        return await self._run(vmx_path, "Serial", "SetPresent", f"serial{index}", _bool(present))

    async def serial_purge(self, vmx_path: str, index: int) -> str:
        return await self._run(vmx_path, "Serial", "Purge", f"serial{index}")

    # === Sata ===
    async def sata_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Sata", "query")

    async def sata_set_present(self, vmx_path: str, adapter: int, present: bool) -> str:
        return await self._run(vmx_path, "Sata", "SetPresent", f"sata{adapter}", _bool(present))

    async def sata_purge(self, vmx_path: str, adapter: int) -> str:
        return await self._run(vmx_path, "Sata", "Purge", f"sata{adapter}")

    # === Nvme ===
    async def nvme_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "Nvme", "query")

    async def nvme_set_present(self, vmx_path: str, adapter: int, present: bool) -> str:
        return await self._run(vmx_path, "Nvme", "SetPresent", f"nvme{adapter}", _bool(present))

    async def nvme_purge(self, vmx_path: str, adapter: int) -> str:
        return await self._run(vmx_path, "Nvme", "Purge", f"nvme{adapter}")

    # === VProbes ===
    async def vprobes_query(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "VProbes", "Query")

    async def vprobes_set_enabled(self, vmx_path: str, enabled: bool) -> str:
        return await self._run(vmx_path, "VProbes", "SetEnabled", _bool(enabled))

    async def vprobes_load(self, vmx_path: str, script_path: str) -> str:
        return await self._run(vmx_path, "VProbes", "Load", script_path)

    async def vprobes_reset(self, vmx_path: str) -> str:
        return await self._run(vmx_path, "VProbes", "Reset")
