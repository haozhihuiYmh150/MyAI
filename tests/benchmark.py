#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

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


def stream_completion(url: str, alias: str) -> tuple[int | None, int, dict, dict]:
    payload = {
        "model": alias,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": MAX_TOKENS,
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


def non_stream_completion(url: str, alias: str) -> tuple[dict, dict]:
    payload = {
        "model": alias,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": MAX_TOKENS,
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--output", default="benchmark.json")
    parser.add_argument("--runtime-dir", default=None)
    args = parser.parse_args()

    package = Path(args.package).resolve()
    env_map = read_env(package / "runtime.env")
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    package_name = manifest.get("package") or package.name
    runtime_root = locate_runtime(package, env_map, args.runtime_dir)
    server = find_binary(runtime_root / "runtime" / "llama-cpu", {"llama-server", "llama-server.exe"})

    model_root = package if (package / env_map["MYAI_MODEL_FILENAME"]).is_file() else package / "models"
    model = model_root / env_map["MYAI_MODEL_FILENAME"]
    draft = None
    draft_name = env_map.get("MYAI_SPEC_DRAFT_MODEL")
    if draft_name:
        draft = model_root / draft_name
    alias = env_map.get("MYAI_MODEL_ALIAS", "myai-ornith-9b-q4")
    threads = int(os.environ.get("MYAI_THREADS", "2"))
    kv_type = env_map.get("MYAI_KV_CACHE_TYPE", "q8_0")
    spec_type = env_map.get("MYAI_SPEC_TYPE")
    spec_n = env_map.get("MYAI_SPEC_DRAFT_N_MAX", "3")
    port = free_port()

    cmd = [
        str(server), "-m", str(model), "--alias", alias, "-c", "0", "-np", "1",
        "-ngl", "0", "--fit", "off", "-t", str(threads),
    ]
    if kv_type and kv_type != "f16":
        cmd += ["-ctk", kv_type, "-ctv", kv_type]
    if spec_type:
        cmd += ["--spec-type", spec_type, "--spec-draft-n-max", spec_n]
    if draft:
        cmd += ["--spec-draft-model", str(draft)]
    cmd += ["--host", "127.0.0.1", "--port", str(port)]

    log_file = tempfile.NamedTemporaryFile(prefix="myai-benchmark-", suffix=".log", delete=False)
    log_path = Path(log_file.name)
    process = None
    try:
        process = subprocess.Popen(
            cmd,
            cwd=str(server.parent),
            env=configure_lib_env(server),
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        log_file.close()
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

        endpoint = f"http://127.0.0.1:{port}/v1/chat/completions"
        ttft_ms, stream_total_ms, timings, usage = stream_completion(endpoint, alias)
        if not timings:
            timings, fallback_usage = non_stream_completion(endpoint, alias)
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
        if ttft_ms is None or (stream_total_ms > 0 and ttft_ms >= stream_total_ms * 0.95):
            if prompt_ms is not None and predicted_ms is not None and predicted_n:
                ttft_ms = int(prompt_ms + predicted_ms / predicted_n)
            elif prompt_ms is not None:
                ttft_ms = int(prompt_ms)
        launcher_metrics = parse_launcher_bench(package)
        result = {
            "schema": 1,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "commit": os.environ.get("GITHUB_SHA", ""),
            "package": package_name,
            "variant": "DFlash" if "dflash" in package_name.lower() else "Standard",
            "os": f"{platform.system()} {platform.release()}",
            "cpu": cpu_name(),
            "threads": threads,
            "backend": "cpu",
            "server_ready_ms": server_ready_ms,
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
            "agent": {
                "runtime_extract_ms": launcher_metrics.get("runtime_extract"),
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
    except Exception as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr, flush=True)
        if log_path.is_file():
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            print(tail, file=sys.stderr, flush=True)
        return 1
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        log_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
