"""Portable host telemetry and inference admission estimates."""

import csv
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import shutil
import subprocess

MIB = 1024 * 1024


@dataclass(frozen=True)
class GPU:
    name: str
    total_mib: int
    free_mib: int


@dataclass(frozen=True)
class Hardware:
    system: str
    cpu: str
    ram_total_mib: int | None
    ram_available_mib: int | None
    gpus: tuple[GPU, ...]

    @property
    def gpu(self) -> GPU | None:
        return max(self.gpus, key=lambda gpu: (gpu.total_mib, gpu.free_mib), default=None)


def memory() -> tuple[int | None, int | None]:
    if os.name == "nt":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                ("page_total", ctypes.c_uint64), ("page_free", ctypes.c_uint64),
                ("virtual_total", ctypes.c_uint64), ("virtual_free", ctypes.c_uint64),
                ("extended", ctypes.c_uint64),
            ]
        info = MemoryStatus()
        info.length = ctypes.sizeof(info)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            return info.total // MIB, info.available // MIB
        return None, None
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        total, available = (int(fields[name].split()[0]) // 1024 for name in ("MemTotal", "MemAvailable"))
    except (OSError, KeyError, ValueError):
        return None, None
    try:
        group = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                     if line.startswith("0::/"))
        root = Path("/sys/fs/cgroup").resolve()
        current = (root / group.lstrip("/")).resolve()
        while current.is_relative_to(root):
            limit = (current / "memory.max").read_text().strip()
            if limit != "max":
                total = min(total, int(limit) // MIB)
                used = int((current / "memory.current").read_text())
                available = min(available, max(0, (int(limit) - used) // MIB))
            if current == root:
                break
            current = current.parent
    except (OSError, ValueError, StopIteration):
        pass
    return total, available


def cpu_name() -> str:
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    try:
        return next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith("model name"))
    except (OSError, StopIteration):
        return platform.processor() or platform.machine()


def gpus() -> tuple[GPU, ...]:
    executable = shutil.which("nvidia-smi")
    if executable is None and Path("/usr/lib/wsl/lib/nvidia-smi").is_file():
        executable = "/usr/lib/wsl/lib/nvidia-smi"
    if executable is None:
        return ()
    try:
        result = subprocess.run(
            [executable, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    detected = []
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) == 3 and row[1].strip().isdigit() and row[2].strip().isdigit():
            total, free = int(row[1]), int(row[2])
            if total > 0 and free <= total:
                detected.append(GPU(row[0].strip(), total, free))
    return tuple(detected)


def detect() -> Hardware:
    total, available = memory()
    system = platform.system()
    if system == "Linux" and "microsoft" in platform.release().lower():
        system = "WSL2" if "wsl2" in platform.release().lower() else "WSL"
    return Hardware(system, cpu_name(), total, available, gpus())


class ResourcesBusy(RuntimeError):
    """Transient shortage. Leave the existing task queued."""
