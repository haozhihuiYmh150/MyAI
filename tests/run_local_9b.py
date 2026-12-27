#!/usr/bin/env python3
"""Start the cached 9B model and OpenCode CLI for an interactive local session."""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from hardware import report, runtime_limits


def request_json(url: str, payload: dict | None = None, timeout: float = 10) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    request = urllib.request.Request(url, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo / "packaging/manifest.json").read_text())
    model_info = manifest["models"]["ornith-9b-q4"]
    spec_args = []
    if model_info.get("spec_type"):
        spec_args = ["--spec-type", model_info["spec_type"], "--spec-draft-n-max", str(model_info.get("spec_draft_n_max", 3))]
    kv_type = model_info.get("kv_cache_type", "q8_0")
    kv_args = [] if kv_type == "f16" else ["-ctk", kv_type, "-ctv", kv_type]
    cache = Path(os.environ.get("MYAI_MODEL_CACHE", "/tmp/opencode/myai-models"))
    model = cache / model_info["filename"]
    if not model.is_file():
        raise FileNotFoundError(f"Cached 9B model not found: {model}")

    hardware = report(repo)
    if hardware["dram_available_gb"] < model_info["min_dram_gb"]:
        raise RuntimeError("Available DRAM is below the model profile minimum")
    limits = runtime_limits(hardware, model_info)
    if limits["ram_budget_gb"] < model_info["min_dram_gb"]:
        raise RuntimeError(
            f"RAM budget {limits['ram_budget_gb']} GB is below the model minimum "
            f"{model_info['min_dram_gb']} GB"
        )

    is_linux = sys.platform.startswith("linux")
    is_windows = os.name == "nt"
    cpu_target = "ubuntu-x64" if is_linux else "macos-arm64" if sys.platform == "darwin" else "windows-x64-cpu"
    cuda_target = "ubuntu-x64-cuda-12.8" if is_linux else "windows-x64-cuda-12.4" if is_windows else None
    artifacts = manifest["llama_cpp"]["artifacts"]
    cuda_compatible = True
    if is_linux and cuda_target in artifacts:
        required = artifacts[cuda_target].get("min_glibc")
        if required:
            current = platform.libc_ver()[1]
            try:
                cuda_compatible = tuple(map(int, current.split(".")[:2])) >= tuple(map(int, required.split(".")[:2]))
            except ValueError:
                cuda_compatible = False
    use_cuda = bool(cuda_target and cuda_target in artifacts and cuda_compatible
                    and limits["gpu_index"] is not None)
    if cuda_target in artifacts and not cuda_compatible:
        print(f"CUDA runtime requires glibc {artifacts[cuda_target]['min_glibc']}, using CPU", flush=True)
    if "MYAI_NGL" in os.environ:
        forced_ngl = int(os.environ["MYAI_NGL"])
        if forced_ngl == 0:
            use_cuda = False
        elif not use_cuda:
            raise RuntimeError("CUDA requested but no suitable GPU/CUDA runtime is available")
    ngl = -1 if use_cuda else 0
    target = cuda_target if use_cuda else cpu_target
    opencode_target = "ubuntu-x64" if is_linux else "macos-arm64" if sys.platform == "darwin" else "windows-x64-cpu"

    runtime_root = Path(os.environ.get("MYAI_RUNTIME_CACHE", str(cache.parent))) / f"myai-runtime-{target}"
    runtime_root.mkdir(parents=True, exist_ok=True)
    llama_info = artifacts[target]
    opencode_info = manifest["opencode"]["artifacts"][opencode_target]
    from real_smoke import cudart_library_dirs, download, extract, find_binary, sha256

    if sha256(model) != model_info["sha256"]:
        raise RuntimeError("Cached 9B model SHA256 mismatch")

    def ensure_artifact(info: dict, fallback_dirs: list[Path], directory: str, name: str,
                        legacy_paths: dict[str, Path] | None = None) -> Path:
        parts = [info]
        if info.get("cudart"):
            parts.append(info["cudart"])
        archives = []
        for part in parts:
            archive = runtime_root / part["filename"]
            if not archive.is_file():
                legacy = (legacy_paths or {}).get(part["filename"])
                if legacy and legacy.is_file():
                    archive = legacy
                else:
                    for folder in fallback_dirs:
                        candidate = folder / part["filename"]
                        if candidate.is_file():
                            archive = candidate
                            break
                    else:
                        archive = runtime_root / part["filename"]
                        download(part["url"], archive)
            if sha256(archive) != part["sha256"]:
                raise RuntimeError(f"SHA256 mismatch: {archive.name}")
            archives.append(archive)
        extracted = runtime_root / directory
        binary_name = name + (".exe" if os.name == "nt" else "")
        existing = list(extracted.rglob(binary_name)) if extracted.exists() else []
        if len(existing) == 1:
            return existing[0]
        if extracted.exists():
            shutil.rmtree(extracted)
        for archive in archives:
            extract(archive, extracted)
        return find_binary(extracted, name)

    legacy_llama = ({llama_info["filename"]: cache.parent / "myai-manual/llama.tar.gz"}
                    if target == "ubuntu-x64" else {})
    llama = ensure_artifact(
        llama_info,
        [cache.parent / "myai-manual", cache.parent / "myai-cuda", runtime_root],
        "llama",
        "llama-server",
        legacy_llama,
    )
    opencode = ensure_artifact(
        opencode_info,
        [cache.parent / "myai-debug", runtime_root],
        "opencode",
        "opencode",
    )

    base_env = os.environ.copy()
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
        base_env.pop(key, None)
    if use_cuda and limits["gpu_index"] is not None:
        base_env["CUDA_VISIBLE_DEVICES"] = str(limits["gpu_index"])
    if llama_info.get("cudart"):
        cudart_dirs = cudart_library_dirs(llama.parents[1])
        if cudart_dirs:
            key = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
            base_env[key] = os.pathsep.join(
                [*(str(d) for d in cudart_dirs), base_env.get(key, "")]
            ).strip(os.pathsep)

    print(
        f"Limits: threads={limits['threads']}, RAM budget={limits['ram_budget_gb']} GB, "
        f"GPU layers={ngl}, GPU index={limits['gpu_index']}",
        flush=True,
    )
    port = free_port()
    server_log = runtime_root / "llama-server-interactive.log"
    server_output = server_log.open("wb")
    server = subprocess.Popen(
        [str(llama), "-m", str(model), "--alias", "myai-ornith-9b-q4", "-c", "0",
         "-ngl", str(ngl), "-t", str(limits["threads"]), *kv_args, *spec_args,
         "--host", "127.0.0.1", "--port", str(port), "-np", "1"],
        cwd=llama.parent, env=base_env, stdout=server_output, stderr=subprocess.STDOUT,
    )
    try:
        base_url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 240
        load_started = time.perf_counter()
        while time.monotonic() < deadline:
            if server.poll() is not None:
                raise RuntimeError("llama-server exited during model loading")
            try:
                if request_json(f"{base_url}/health", timeout=2).get("status") == "ok":
                    break
            except OSError:
                time.sleep(1)
        else:
            raise TimeoutError("llama-server did not become ready")

        load_seconds = time.perf_counter() - load_started
        props = request_json(f"{base_url}/props")
        context = props["default_generation_settings"]["n_ctx"]
        print(f"Model loaded in: {load_seconds:.2f}s; context: {context} tokens; GPU layers: {ngl}", flush=True)
        started = time.perf_counter()
        result = request_json(f"{base_url}/v1/chat/completions", {
            "model": "myai-ornith-9b-q4",
            "messages": [{"role": "user", "content": "Reply with exactly OK."}],
            "max_tokens": 1024,
            "temperature": 0,
        }, timeout=300)
        elapsed = time.perf_counter() - started
        choice = (result.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content") or "").strip()
        usage = result.get("usage") or {}
        tokens = usage.get("completion_tokens", 0)
        speed = tokens / elapsed if tokens else 0
        print(f"Warm-up response: {content!r}", flush=True)
        print(f"First request latency: {elapsed:.2f}s; output tokens: {tokens}; throughput: {speed:.2f} tok/s", flush=True)

        home = runtime_root / "interactive-home"
        for subdir in (".config", ".local/share", ".cache", ".local/state"):
            (home / subdir).mkdir(parents=True, exist_ok=True)
        env = base_env.copy()
        for key in list(env):
            if key == "OPENCODE" or key.startswith("OPENCODE_"):
                env.pop(key, None)
        env.update({
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_STATE_HOME": str(home / ".local/state"),
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
            "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
        })
        workspace = runtime_root / "interactive-workspace"
        workspace.mkdir(exist_ok=True)
        (workspace / "opencode.json").write_text(json.dumps({
            "$schema": "https://opencode.ai/config.json",
            "provider": {"llama.cpp": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "My AI local 9B",
                "options": {"baseURL": f"{base_url}/v1"},
                "models": {"myai-ornith-9b-q4": {
                    "name": "Ornith 1.0 9B Q4_K_M",
                    "limit": {"context": context, "output": min(4096, context // 4)},
                }},
            }},
            "model": "llama.cpp/myai-ornith-9b-q4",
            "small_model": "llama.cpp/myai-ornith-9b-q4",
            "enabled_providers": ["llama.cpp"],
            "permission": {"*": "ask", "read": "allow", "external_directory": "ask"},
        }, indent=2) + "\n", encoding="utf-8")
        print(f"Starting interactive OpenCode in {workspace}", flush=True)
        print("Type /exit or press Ctrl+C to stop OpenCode and llama-server.", flush=True)
        return subprocess.call([str(opencode)], cwd=workspace, env={**env, "PWD": str(workspace)})
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=15)
        server_output.close()
        print("llama-server stopped", flush=True)
        print(f"llama-server log: {server_log}", flush=True)

if __name__ == "__main__":
    raise SystemExit(main())
