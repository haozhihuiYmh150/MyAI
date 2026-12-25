#!/usr/bin/env python3
"""Run a real CPU llama.cpp inference smoke test without external packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from hardware import report, select_model


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, destination: Path) -> None:
    started = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": "MyAI-real-smoke"})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output, length=1024 * 1024)
    elapsed = time.monotonic() - started
    mb = destination.stat().st_size / 1e6
    print(f"Download: {mb:.2f} MB in {elapsed:.2f}s ({mb / elapsed:.2f} MB/s)", flush=True)


def verify(path: Path, expected: str) -> None:
    actual = sha256(path)
    if actual != expected:
        raise RuntimeError("SHA256 mismatch")


def extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as package:
            package.extractall(destination)
        return
    with tarfile.open(archive, "r:gz") as package:
        if sys.version_info >= (3, 12):
            package.extractall(destination, filter="data")
        else:
            package.extractall(destination)


def find_binary(root: Path, name: str) -> Path:
    names = {name + ".exe", name}
    matches = [path for path in root.rglob("*") if path.is_file() and path.name in names]
    if len(matches) != 1:
        raise RuntimeError("Expected one executable")
    binary = matches[0]
    if os.name != "nt":
        binary.chmod(binary.stat().st_mode | 0o111)
    return binary


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(url: str, payload: dict | None = None, timeout: float = 10) -> dict:
    data = None
    headers = {"User-Agent": "MyAI-real-smoke"}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    # Never send loopback health/API calls through a developer's HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def wait_until_ready(base_url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Server exited before ready")
        try:
            if request_json(f"{base_url}/health", timeout=2).get("status") == "ok":
                return
        except OSError:
            pass
        time.sleep(1)
    raise TimeoutError("Server did not become ready")


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=15)


def main(session: Path) -> int:
    parser = argparse.ArgumentParser()
    manifest = json.loads((Path(__file__).resolve().parents[1] / "packaging/manifest.json").read_text())
    parser.add_argument("--target", required=True, choices=manifest["llama_cpp"]["artifacts"])
    parser.add_argument("--available-models", default="smoke", choices=("smoke",))
    args = parser.parse_args()
    llama = manifest["llama_cpp"]["artifacts"][args.target]
    hardware = report(".")
    hardware_json = json.dumps(hardware, indent=2)
    (session / "hardware.json").write_text(hardware_json + "\n", encoding="utf-8")
    print(hardware_json)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as output:
            output.write("## My AI target hardware\n\n")
            output.write("```json\n")
            output.write(hardware_json)
            output.write("\n```\n\n")
    model_name = select_model(hardware, manifest["models"], {args.available_models})
    gguf = manifest["models"][model_name]
    (session / "selection.json").write_text(json.dumps({
        "available_models": [args.available_models],
        "selected_model": model_name,
        "filename": gguf["filename"],
    }, indent=2) + "\n", encoding="utf-8")
    (session / "versions.json").write_text(json.dumps({
        "llama_cpp": manifest["llama_cpp"]["version"],
        "opencode": manifest["opencode"]["version"],
    }, indent=2) + "\n", encoding="utf-8")
    cli = manifest["opencode"]["artifacts"][args.target]
    version = manifest["opencode"]["version"]

    with tempfile.TemporaryDirectory(prefix="myai-real-smoke-") as temporary:
        root = Path(temporary)
        llama_archive = root / llama["filename"]
        model = root / gguf["filename"]
        llama_root = root / "llama"
        def event(status):
            with (session / "launcher.log").open("a", encoding="utf-8") as output:
                print(status, file=output)
            print(status, flush=True)

        event("llama_download")
        download(llama["url"], llama_archive)
        verify(llama_archive, llama["sha256"])
        extract(llama_archive, llama_root)
        server = find_binary(llama_root, "llama-server")

        event("model_download")
        download(f"https://huggingface.co/{gguf['repository']}/resolve/{gguf['revision']}/{model.name}", model)
        verify(model, gguf["sha256"])

        event("server_start")
        port = free_port()
        process = subprocess.Popen(
            [str(server), "-m", str(model), "--alias", "local-smoke-model", "-c", "2048",
             "-ngl", "0", "--host", "127.0.0.1", "--port", str(port)],
            cwd=server.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            wait_until_ready(base_url, process)
            event("server_ready")
            response = request_json(
                f"{base_url}/v1/chat/completions",
                {
                    "model": "local-smoke-model",
                    "messages": [{"role": "user", "content": "Reply with a short greeting."}],
                    "max_tokens": 32,
                    "temperature": 0,
                },
                timeout=30,
            )
            choices = response.get("choices") or []
            content = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
            if not content.strip():
                raise RuntimeError("Empty completion")
            event("completion_ok")
        finally:
            stop(process)
            event(f"server_exit={process.returncode}")

        if process.poll() is None:
            raise RuntimeError("llama-server was not cleaned up")
        event("opencode_check")
        archive = root / cli["filename"]
        download(f"https://github.com/anomalyco/opencode/releases/download/v{version}/{archive.name}", archive)
        verify(archive, cli["sha256"])
        extract(archive, root / "cli")
        opencode = find_binary(root / "cli", "opencode")
        actual = subprocess.check_output([str(opencode), "--version"], cwd=root, timeout=30,
                                         stderr=subprocess.DEVNULL, text=True).strip()
        if actual != version:
            raise RuntimeError("OpenCode version mismatch")
        event("opencode_version_ok")
    return 0


def run() -> int:
    session_id = time.strftime("%Y-%m-%dT%H-%M-%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8]
    session = Path(os.environ.get("MYAI_LOG_ROOT", "logs")) / session_id
    print(f"diagnostic session: {session_id}", flush=True)
    try:
        session.mkdir(parents=True)
        return main(session)
    except Exception as error:
        code = "TIMEOUT" if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)) else "SMOKE_FAILED"
        print(code, file=sys.stderr)
        try:
            (session / "error.json").write_text(json.dumps({"code": code}), encoding="utf-8")
        except OSError:
            print("LOG_WRITE_FAILED", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
