#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from hardware import report as hardware_report

PROMPT = "Write a Python function named add that returns the sum of two integers. Reply with code only."
MAX_TOKENS = 32
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def find_binary(root: Path, names: set[str]) -> Path:
    for path in root.rglob("*"):
        if path.is_file() and path.name in names:
            return path
    raise RuntimeError(f"Binary not found under {root}: {sorted(names)}")


def find_server(runtime_root: Path, backend: str) -> Path:
    names = {"llama-server", "llama-server.exe"}
    preferred = "llama-cuda" if backend == "gpu" else "llama-cpu"
    for candidate in (preferred, "llama"):
        directory = runtime_root / "runtime" / candidate
        if directory.is_dir():
            try:
                return find_binary(directory, names)
            except RuntimeError:
                continue
    raise RuntimeError(f"llama-server not found for backend={backend} under {runtime_root}")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_get(url: str, timeout: float = 2.0) -> str:
    with LOCAL_OPENER.open(url, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def cpu_name() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    if os.name == "nt":
        return os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or "unknown"
    return platform.processor() or platform.machine() or "unknown"


def parse_launcher_bench(package: Path) -> dict[str, int]:
    logs = sorted((package / "logs").glob("*/launcher.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    metrics: dict[str, int] = {}
    if not logs:
        return metrics
    for line in logs[0].read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.fullmatch(r"bench_([a-z0-9_]+)_ms=(\d+)", line.strip())
        if match:
            metrics[match.group(1)] = int(match.group(2))
    return metrics


def locate_runtime(package: Path, env_map: dict[str, str], runtime_base: str | None) -> Path:
    runtime_id = env_map.get("MYAI_RUNTIME_ID", "")
    candidates: list[Path] = []
    if runtime_base:
        candidates.append(Path(runtime_base) / runtime_id)
    env_runtime = os.environ.get("MYAI_RUNTIME_DIR")
    if env_runtime:
        candidates.append(Path(env_runtime) / runtime_id)
    candidates.append(package / "runtime")
    candidates.append(package)
    for candidate in candidates:
        if (candidate / "runtime").is_dir():
            return candidate
    raise RuntimeError(f"Runtime directory not found for {package}")


def configure_lib_env(server: Path) -> dict[str, str]:
    env = os.environ.copy()
    dirs = [str(server.parent)]
    for path in server.parent.rglob("*"):
        if not path.is_file():
            continue
        name = path.name
        if name.startswith(("libggml", "libllama", "libcudart")) or path.suffix.lower() == ".dll":
            dirs.append(str(path.parent))
    dirs = list(dict.fromkeys(dirs))
    if os.name == "nt":
        env["PATH"] = ";".join(dirs + [env.get("PATH", "")])
    elif sys.platform == "darwin":
        env["DYLD_LIBRARY_PATH"] = ":".join(dirs + [env.get("DYLD_LIBRARY_PATH", "")])
    else:
        env["LD_LIBRARY_PATH"] = ":".join(dirs + [env.get("LD_LIBRARY_PATH", "")])
    return env


def detect_nvidia_gpus() -> list[dict]:
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in output.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) < 4:
            continue
        try:
            gpus.append({
                "index": int(fields[0]),
                "name": fields[1],
                "vram_total_gb": round(float(fields[2]) / 1024, 2),
                "vram_free_gb": round(float(fields[3]) / 1024, 2),
            })
        except ValueError:
            continue
    return gpus


def gpu_process_vram_mb(pid: int) -> float | None:
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    total = 0.0
    found = False
    for line in output.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) < 2:
            continue
        try:
            if int(fields[0]) == pid:
                total += float(fields[1])
                found = True
        except ValueError:
            continue
    return total if found else 0.0


def linux_rss_bytes(pid: int) -> int:
    stack = [pid]
    seen: set[int] = set()
    total = 0
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            status = Path(f"/proc/{current}/status").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                try:
                    total += int(line.split()[1]) * 1024
                except (IndexError, ValueError):
                    pass
                break
        try:
            children = Path(f"/proc/{current}/task/{current}/children").read_text().split()
            for child in children:
                if child.isdigit():
                    stack.append(int(child))
        except OSError:
            pass
    return total


def windows_rss_bytes(pid: int) -> int:
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
        if not handle:
            return 0
        try:
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return 0
            return int(counters.WorkingSetSize)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return 0


def macos_rss_bytes(pid: int) -> int:
    try:
        output = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True, stderr=subprocess.DEVNULL, timeout=5)
        return int(output.strip().split()[0]) * 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def process_rss_bytes(pid: int) -> int:
    if os.name == "nt":
        return windows_rss_bytes(pid)
    if sys.platform == "darwin":
        return macos_rss_bytes(pid)
    return linux_rss_bytes(pid)


class ResourceSampler:
    def __init__(self, pid: int, gpu_index: int | None = None, interval: float = 0.5):
        self.pid = pid
        self.gpu_index = gpu_index
        self.interval = interval
        self.peak_rss_bytes = 0
        self.peak_vram_mb = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample(self) -> None:
        rss = process_rss_bytes(self.pid)
        if rss > self.peak_rss_bytes:
            self.peak_rss_bytes = rss
        if self.gpu_index is not None:
            vram = gpu_process_vram_mb(self.pid)
            if vram is not None and vram > self.peak_vram_mb:
                self.peak_vram_mb = vram

    def _run(self) -> None:
        self._sample()
        while not self._stop.wait(self.interval):
            self._sample()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._sample()


def stream_completion(url: str, alias: str, prompt: str = PROMPT, max_tokens: int = MAX_TOKENS) -> tuple[int | None, int, dict, dict]:
    payload = {
        "model": alias,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    first_content_ms: int | None = None
    timings: dict = {}
    usage: dict = {}
    with LOCAL_OPENER.open(request, timeout=240) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(chunk.get("timings"), dict):
                timings = chunk["timings"]
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content") and first_content_ms is None:
                    first_content_ms = int((time.monotonic() - started) * 1000)
    total_ms = int((time.monotonic() - started) * 1000)
    return first_content_ms, total_ms, timings, usage


def non_stream_completion(url: str, alias: str, prompt: str = PROMPT, max_tokens: int = MAX_TOKENS) -> tuple[dict, dict]:
    payload = {
        "model": alias,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": False,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with LOCAL_OPENER.open(request, timeout=240) as response:
        body = json.loads(response.read().decode("utf-8", "replace"))
    return body.get("timings") or {}, body.get("usage") or {}


def run_once(
    server: Path,
    model: Path,
    alias: str,
    threads: int,
    kv_type: str,
    spec_type: str | None,
    spec_n: str,
    draft: Path | None,
    backend: str,
    gpu_index: int | None,
    prompt: str,
    max_tokens: int,
) -> dict:
    port = free_port()
    ngl = "auto" if backend == "gpu" else "0"
    fit = "on" if backend == "gpu" else "off"
    cmd = [
        str(server), "-m", str(model), "--alias", alias, "-np", "1",
        "-ngl", ngl, "--fit", fit, "-t", str(threads),
    ]
    # Match launcher GPU auto-fit: passing -c 0 can cause partial CPU offload.
    if backend == "cpu":
        cmd += ["-c", "0"]
    if kv_type and kv_type != "f16":
        cmd += ["-ctk", kv_type, "-ctv", kv_type]
    if spec_type:
        cmd += ["--spec-type", spec_type, "--spec-draft-n-max", spec_n]
    if draft:
        cmd += ["--spec-draft-model", str(draft)]
    cmd += ["--host", "127.0.0.1", "--port", str(port)]

    env = configure_lib_env(server)
    if backend == "gpu" and gpu_index is not None:
        env["CUDA_VISIBLE_DEVICES"] = str(gpu_index)
    elif backend == "cpu":
        env.pop("CUDA_VISIBLE_DEVICES", None)

    log_file = tempfile.NamedTemporaryFile(prefix="myai-benchmark-", suffix=".log", delete=False)
    log_path = Path(log_file.name)
    process = None
    sampler = None
    try:
        process = subprocess.Popen(
            cmd,
            cwd=str(server.parent),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        log_file.close()
        sampler = ResourceSampler(process.pid, gpu_index if backend == "gpu" else None)
        sampler.start()
        started = time.monotonic()
        deadline = started + 240
        ready = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"llama-server exited with code {process.returncode}")
            try:
                if '"status":"ok"' in http_get(f"http://127.0.0.1:{port}/health").replace(" ", ""):
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if not ready:
            raise RuntimeError("llama-server health check timed out")
        server_ready_ms = int((time.monotonic() - started) * 1000)

        props = json.loads(http_get(f"http://127.0.0.1:{port}/props", timeout=5))
        context = (props.get("default_generation_settings") or {}).get("n_ctx")
        endpoint = f"http://127.0.0.1:{port}/v1/chat/completions"
        ttft_ms, stream_total_ms, timings, usage = stream_completion(endpoint, alias, prompt, max_tokens)
        if not timings:
            timings, fallback_usage = non_stream_completion(endpoint, alias, prompt, max_tokens)
            if not usage:
                usage = fallback_usage

        prompt_n = timings.get("prompt_n") or usage.get("prompt_tokens")
        predicted_n = timings.get("predicted_n") or usage.get("completion_tokens")
        prompt_ms = timings.get("prompt_ms")
        predicted_ms = timings.get("predicted_ms")
        prompt_per_second = timings.get("prompt_per_second")
        predicted_per_second = timings.get("predicted_per_second")
        draft_n = timings.get("draft_n")
        draft_accepted = timings.get("draft_n_accepted")
        accept_rate = (draft_accepted / draft_n) if draft_n else None
        sampler.stop()
        return {
            "server_ready_ms": server_ready_ms,
            "context_tokens": context,
            "ttft_ms": ttft_ms,
            "stream_total_ms": stream_total_ms,
            "prompt_tokens": prompt_n,
            "predicted_tokens": predicted_n,
            "prompt_ms": prompt_ms,
            "predicted_ms": predicted_ms,
            "prompt_per_second": prompt_per_second,
            "predicted_per_second": predicted_per_second,
            "draft_n": draft_n,
            "draft_n_accepted": draft_accepted,
            "draft_accept_rate": accept_rate,
            "peak_rss_gb": round(sampler.peak_rss_bytes / (1024 ** 3), 2),
            "peak_vram_gb": round(sampler.peak_vram_mb / 1024, 2) if backend == "gpu" else None,
        }
    except Exception as exc:
        tail = ""
        try:
            if log_path.is_file():
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
        except OSError:
            pass
        message = f"{exc}\n{tail}" if tail else str(exc)
        raise RuntimeError(message) from exc
    finally:
        if sampler is not None:
            sampler.stop()
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        log_path.unlink(missing_ok=True)


def median_metric(items: list[dict], key: str):
    values = [item[key] for item in items if isinstance(item.get(key), (int, float))]
    return statistics.median(values) if values else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--output", default="benchmark.json")
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--backend", choices=("cpu", "gpu", "auto"), default="cpu")
    parser.add_argument("--gpu-index", type=int, default=None)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    args = parser.parse_args()

    package = Path(args.package).resolve()
    env_map = read_env(package / "runtime.env")
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    package_name = manifest.get("package") or package.name
    runtime_root = locate_runtime(package, env_map, args.runtime_dir)
    model_root = package if (package / env_map["MYAI_MODEL_FILENAME"]).is_file() else package / "models"
    model = model_root / env_map["MYAI_MODEL_FILENAME"]
    draft = None
    draft_name = env_map.get("MYAI_SPEC_DRAFT_MODEL")
    if draft_name:
        draft = model_root / draft_name
    alias = env_map.get("MYAI_MODEL_ALIAS", "myai-ornith-9b-q4")
    threads = args.threads if args.threads is not None else int(os.environ.get("MYAI_THREADS", "2"))
    kv_type = env_map.get("MYAI_KV_CACHE_TYPE", "q8_0")
    spec_type = env_map.get("MYAI_SPEC_TYPE")
    spec_n = env_map.get("MYAI_SPEC_DRAFT_N_MAX", "3")
    gpus = detect_nvidia_gpus()
    min_vram = float(os.environ.get("MYAI_MIN_VRAM_GB", "8"))
    backend = args.backend
    gpu_index = args.gpu_index
    if backend == "auto":
        candidates = [gpu for gpu in gpus if gpu["vram_free_gb"] >= min_vram]
        if candidates and (runtime_root / "runtime" / "llama-cuda").is_dir():
            backend = "gpu"
        else:
            backend = "cpu"
    if backend == "gpu":
        if gpu_index is None and gpus:
            gpu_index = max(gpus, key=lambda gpu: gpu["vram_free_gb"])["index"]
        server = find_server(runtime_root, "gpu")
    else:
        gpu_index = None
        server = find_server(runtime_root, "cpu")

    runs: list[dict] = []
    try:
        for _ in range(max(1, args.runs)):
            runs.append(run_once(
                server=server,
                model=model,
                alias=alias,
                threads=threads,
                kv_type=kv_type,
                spec_type=spec_type,
                spec_n=spec_n,
                draft=draft,
                backend=backend,
                gpu_index=gpu_index,
                prompt=args.prompt,
                max_tokens=args.max_tokens,
            ))
    except Exception as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr, flush=True)
        return 1

    launcher_metrics = parse_launcher_bench(package)
    machine = hardware_report(package)
    selected_gpu = next((gpu for gpu in gpus if gpu["index"] == gpu_index), None)
    if selected_gpu is None and gpus:
        selected_gpu = gpus[0]
    peak_rss_values = [run["peak_rss_gb"] for run in runs if isinstance(run.get("peak_rss_gb"), (int, float))]
    peak_vram_values = [run["peak_vram_gb"] for run in runs if isinstance(run.get("peak_vram_gb"), (int, float))]
    contexts = [run["context_tokens"] for run in runs if isinstance(run.get("context_tokens"), (int, float))]
    result = {
        "schema": 1,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "package": package_name,
        "variant": "DFlash" if "dflash" in package_name.lower() else "Standard",
        "os": f"{platform.system()} {platform.release()}",
        "cpu": cpu_name(),
        "cpu_model": machine.get("cpu", {}).get("model"),
        "logical_cores": machine.get("cpu", {}).get("logical_cores"),
        "ram_total_gb": machine.get("dram_gb"),
        "ram_available_gb": machine.get("dram_available_gb"),
        "ram_peak_gb": max(peak_rss_values) if peak_rss_values else None,
        "gpu_model": selected_gpu["name"] if selected_gpu else None,
        "vram_total_gb": selected_gpu["vram_total_gb"] if selected_gpu else None,
        "vram_peak_gb": max(peak_vram_values) if peak_vram_values else None,
        "threads": threads,
        "backend": backend,
        "requested_backend": args.backend,
        "gpu_index": gpu_index,
        "context_tokens": max(contexts) if contexts else None,
        "server_ready_ms": median_metric(runs, "server_ready_ms"),
        "ttft_ms": median_metric(runs, "ttft_ms"),
        "stream_total_ms": median_metric(runs, "stream_total_ms"),
        "prompt_tokens": median_metric(runs, "prompt_tokens"),
        "predicted_tokens": median_metric(runs, "predicted_tokens"),
        "prompt_ms": median_metric(runs, "prompt_ms"),
        "predicted_ms": median_metric(runs, "predicted_ms"),
        "prompt_per_second": median_metric(runs, "prompt_per_second"),
        "predicted_per_second": median_metric(runs, "predicted_per_second"),
        "draft_n": median_metric(runs, "draft_n"),
        "draft_n_accepted": median_metric(runs, "draft_n_accepted"),
        "draft_accept_rate": median_metric(runs, "draft_accept_rate"),
        "runs": runs,
        "agent": {
            "runtime_extract_ms": launcher_metrics.get("runtime_extract"),
            "startup_to_opencode_ms": launcher_metrics.get("startup_to_opencode"),
            "server_ready_ms": launcher_metrics.get("server_ready"),
            "read_ms": launcher_metrics.get("opencode_read"),
            "grep_ms": launcher_metrics.get("opencode_grep"),
        },
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
