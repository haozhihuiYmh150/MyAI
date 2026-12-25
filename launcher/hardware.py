"""Small dependency-free hardware report and model selection helpers."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _gb(value: int | float) -> float:
    return round(float(value) / (1024**3), 2)


def cpu_info() -> dict:
    model = platform.processor() or platform.machine()
    if sys.platform == "linux":
        try:
            for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
                if line.lower().startswith(("model name", "hardware")) and ":" in line:
                    model = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
    elif sys.platform == "darwin":
        model = _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or model
    elif os.name == "nt":
        output = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"])
        model = output.splitlines()[0].strip() if output else model
    return {"model": model, "logical_cores": os.cpu_count() or 1}


def memory_gb() -> float:
    if sys.platform == "linux":
        try:
            line = next(line for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:"))
            return _gb(int(line.split()[1]) * 1024)
        except (OSError, StopIteration, ValueError):
            pass
    if sys.platform == "darwin":
        value = _run(["sysctl", "-n", "hw.memsize"])
        if value.isdigit():
            return _gb(int(value))
    if os.name == "nt":
        value = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"])
        if value.isdigit():
            return _gb(int(value))
    return 0.0


def available_memory_gb() -> float:
    if sys.platform == "linux":
        try:
            line = next(line for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemAvailable:"))
            return _gb(int(line.split()[1]) * 1024)
        except (OSError, StopIteration, ValueError):
            pass
    if sys.platform == "darwin":
        page_size = _run(["sysctl", "-n", "hw.pagesize"])
        if page_size.isdigit():
            vm_stat = _run(["vm_stat"])
            free_pages = 0
            for line in vm_stat.splitlines():
                if line.startswith(("Pages free", "Pages inactive", "Pages speculative")):
                    try:
                        free_pages += int(line.split(":", 1)[1].strip().rstrip("."))
                    except ValueError:
                        pass
            return _gb(free_pages * int(page_size))
    if os.name == "nt":
        value = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"])
        if value.isdigit():
            return _gb(int(value) * 1024)
    return 0.0


def gpu_info() -> list[dict]:
    output = _run([
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.free,driver_version",
        "--format=csv,noheader,nounits",
    ])
    gpus = []
    for line in output.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) >= 4:
            try:
                gpus.append({
                    "vendor": "NVIDIA",
                    "name": fields[0],
                    "vram_gb": round(float(fields[1]) / 1024, 2),
                    "free_vram_gb": round(float(fields[2]) / 1024, 2),
                    "driver": fields[3],
                })
            except ValueError:
                continue
    if gpus:
        return gpus
    if sys.platform == "darwin":
        output = _run(["system_profiler", "SPDisplaysDataType"])
        names = [line.split(":", 1)[1].strip() for line in output.splitlines() if line.strip().startswith("Chipset Model:")]
        return [{"name": name, "vram_gb": None, "free_vram_gb": None} for name in names]
    if os.name == "nt":
        output = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"])
        return [{"name": name, "vram_gb": None, "free_vram_gb": None} for name in output.splitlines() if name]
    return []


def storage_info(path: str | Path) -> dict:
    usage = shutil.disk_usage(path)
    media = "unknown"
    if sys.platform == "linux":
        source = _run(["findmnt", "-n", "-o", "SOURCE", "-T", str(path)])
        if source.startswith("/dev/"):
            rotation = _run(["lsblk", "-dn", "-o", "ROTA", source])
            media = {"0": "non-rotating", "1": "rotating"}.get(rotation, "unknown")
    return {
        "total_gb": _gb(usage.total),
        "free_gb": _gb(usage.free),
        "media": media,
    }


def report(path: str | Path = ".") -> dict:
    return {
        "os": {"system": platform.system(), "machine": platform.machine()},
        "cpu": cpu_info(),
        "dram_gb": memory_gb(),
        "dram_available_gb": available_memory_gb(),
        "gpu": gpu_info(),
        "storage": storage_info(path),
    }


def select_model(report_data: dict, models: dict, available_names: set[str]) -> str:
    free_gb = report_data["storage"]["free_gb"]
    dram_gb = report_data["dram_available_gb"]
    vram_gb = max((gpu.get("free_vram_gb") or 0 for gpu in report_data["gpu"]), default=0)
    candidates = []
    for name, model in models.items():
        if name not in available_names:
            continue
        if dram_gb < model.get("min_dram_gb", 0):
            continue
        if vram_gb < model.get("min_vram_gb", 0):
            continue
        if free_gb < model.get("min_free_disk_gb", 0):
            continue
        candidates.append((model.get("size", 0), name, model))
    if not candidates:
        raise RuntimeError("no model fits current DRAM, GPU and free-disk constraints")
    return max(candidates)[1]

def runtime_limits(report_data: dict, model: dict) -> dict:
    """Reserve headroom instead of letting llama.cpp claim the whole machine."""
    logical = max(1, int(report_data.get("cpu", {}).get("logical_cores") or 1))
    threads = max(1, min(16, logical // 2))
    available_ram = float(report_data.get("dram_available_gb") or 0)
    ram_budget = max(0.0, min(available_ram * 0.75, available_ram - 2.0))
    candidates = []
    for index, gpu in enumerate(report_data.get("gpu", [])):
        free = gpu.get("free_vram_gb")
        if isinstance(free, (int, float)):
            candidates.append((float(free), index))
    best = max(candidates, default=None)
    use_gpu = bool(best and best[0] >= float(model.get("min_vram_gb", 0)))
    return {
        "threads": threads,
        "ram_budget_gb": round(ram_budget, 2),
        "gpu_index": best[1] if use_gpu else None,
        "gpu_layers": -1 if use_gpu else 0,
        "free_vram_gb": round(best[0], 2) if best else 0,
    }
