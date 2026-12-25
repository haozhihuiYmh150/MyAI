#!/usr/bin/env python3
"""Start the cached 9B model and OpenCode CLI for an interactive local session."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from hardware import report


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
    target = "ubuntu-x64" if sys.platform.startswith("linux") else "macos-arm64" if sys.platform == "darwin" else "windows-x64-cpu"
    model_info = manifest["models"]["ornith-9b-q4"]
    cache = Path(os.environ.get("MYAI_MODEL_CACHE", "/tmp/opencode/myai-models"))
    model = cache / model_info["filename"]
    if not model.is_file():
        raise FileNotFoundError(f"Cached 9B model not found: {model}")

    runtime_root = Path(os.environ.get("MYAI_RUNTIME_CACHE", str(cache.parent))) / f"myai-runtime-{target}"
    runtime_root.mkdir(parents=True, exist_ok=True)
    llama_info = manifest["llama_cpp"]["artifacts"][target]
    opencode_info = manifest["opencode"]["artifacts"][target]
    from real_smoke import extract, find_binary, sha256

    if sha256(model) != model_info["sha256"]:
        raise RuntimeError("Cached 9B model SHA256 mismatch")

    def ensure_artifact(info: dict, fallback: Path, directory: str, name: str) -> Path:
        archive = runtime_root / info["filename"]
        if not archive.is_file():
            archive = fallback
        if sha256(archive) != info["sha256"]:
            raise RuntimeError(f"SHA256 mismatch: {archive.name}")
        extracted = runtime_root / directory
        binary_name = name + (".exe" if os.name == "nt" else "")
        existing = list(extracted.rglob(binary_name)) if extracted.exists() else []
        if len(existing) == 1:
            return existing[0]
        if extracted.exists():
            shutil.rmtree(extracted)
        extract(archive, extracted)
        return find_binary(extracted, name)

    llama = ensure_artifact(llama_info, cache.parent / "myai-manual/llama.tar.gz", "llama", "llama-server")
    opencode = ensure_artifact(opencode_info, cache.parent / "myai-debug" / opencode_info["filename"], "opencode", "opencode")
    hardware = report(repo)
    if hardware["dram_available_gb"] < model_info["min_dram_gb"]:
        raise RuntimeError("Available DRAM is below the model profile minimum")
    gpus = [gpu for gpu in hardware["gpu"] if gpu.get("free_vram_gb") is not None]
    ngl = -1 if gpus and max(gpu["free_vram_gb"] for gpu in gpus) >= model_info["min_vram_gb"] else 0
    if os.environ.get("MYAI_NGL"):
        ngl = int(os.environ["MYAI_NGL"])

    port = free_port()
    server_log = runtime_root / "llama-server-interactive.log"
    server_output = server_log.open("wb")
    server = subprocess.Popen(
        [str(llama), "-m", str(model), "--alias", "myai-ornith-9b-q4", "-c", "0", "-ngl", str(ngl),
         "--host", "127.0.0.1", "--port", str(port), "-np", "1"],
        cwd=llama.parent, stdout=server_output, stderr=subprocess.STDOUT,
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
            "max_tokens": 128,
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
        env = os.environ.copy()
        for key in list(env):
            if key == "OPENCODE" or key.startswith("OPENCODE_"):
                env.pop(key, None)
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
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
