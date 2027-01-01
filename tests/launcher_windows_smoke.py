#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

START_TIMEOUT = 300
STOP_TIMEOUT = 30
PORT_RELEASE_TIMEOUT = 20


def free_ports(count: int) -> list[int]:
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sockets.append(sock)
        return [int(sock.getsockname()[1]) for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def latest_log(log_root: Path) -> Path | None:
    logs = sorted(log_root.glob("*/launcher.log"), key=lambda path: path.stat().st_mtime, reverse=True)
    return logs[0] if logs else None


def read_log(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def wait_for_log(proc: subprocess.Popen, log_root: Path, needle: str, timeout: int) -> Path:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        log = latest_log(log_root)
        if needle in read_log(log):
            return log
        if proc.poll() is not None:
            text = read_log(latest_log(log_root))
            raise RuntimeError(f"launcher exited early rc={proc.returncode} before {needle!r}:\n{text[-4000:]}")
        time.sleep(0.5)
    text = read_log(latest_log(log_root))
    raise RuntimeError(f"timed out waiting for {needle!r} in launcher log:\n{text[-4000:]}")


def stop_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    try:
        proc.wait(timeout=STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


def wait_ports_free(ports: list[int], timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all(port_is_free(port) for port in ports):
            return
        time.sleep(0.5)
    busy = [port for port in ports if not port_is_free(port)]
    raise RuntimeError(f"launcher did not release ports after exit: {busy}")


def base_env(log_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("MYAI_") and key not in ("MYAI_RUNTIME_DIR", "MYAI_THREADS"):
            env.pop(key, None)
    workspace = (log_root.parent / (log_root.name + "-workspace")).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    env["MYAI_MIN_DRAM_GB"] = "8"
    env["MYAI_CPU_MIN_DRAM_GB"] = "0"
    env.setdefault("MYAI_THREADS", "2")
    env["MYAI_LOG_ROOT"] = str(log_root)
    env["CI"] = "1"
    env["MYAI_WORKSPACE"] = str(workspace)
    return env


def assert_no_error(log_root: Path) -> None:
    errors = list(log_root.glob("*/error.json"))
    if errors:
        raise RuntimeError(f"launcher wrote error.json: {errors[0].read_text(encoding='utf-8', errors='replace')}")


def run_auto_prefers_web(powershell: str, ps1: Path, package: Path, root: Path) -> dict:
    log_root = root / "web-preferred-logs"
    target = (root / "configured workspace").resolve()
    target.mkdir(parents=True, exist_ok=True)
    workspace_file = package / "config" / "workspace"
    original = workspace_file.read_text(encoding="utf-8") if workspace_file.is_file() else None
    workspace_file.parent.mkdir(parents=True, exist_ok=True)
    workspace_file.write_text(str(target) + "\n", encoding="utf-8")
    llama_port, web_port = free_ports(2)
    env = base_env(log_root)
    env.pop("MYAI_WORKSPACE", None)
    env["MYAI_PORT"] = str(llama_port)
    env["MYAI_WEB_PORT"] = str(web_port)
    proc = subprocess.Popen(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        cwd=str(package), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        log = wait_for_log(proc, log_root, "ui_mode=web", START_TIMEOUT)
        text = read_log(log)
        for needle in ("workspace_source=config", "web_ui_ready", "ui_mode=web"):
            if needle not in text:
                raise RuntimeError(f"{needle} missing from launcher log:\n{text[-4000:]}")
        if "web_ui_failed" in text:
            raise RuntimeError(f"unexpected web_ui_failed:\n{text[-4000:]}")
        config_path = package / "home" / ".config" / "opencode" / "opencode.json"
        if not config_path.is_file():
            raise RuntimeError(f"generated opencode config missing: {config_path}")
        if (target / "opencode.json").exists():
            raise RuntimeError("launcher wrote opencode.json into the configured workspace")
    finally:
        stop_tree(proc)
        if original is None:
            workspace_file.unlink(missing_ok=True)
        else:
            workspace_file.write_text(original, encoding="utf-8")
    assert_no_error(log_root)
    wait_ports_free([llama_port, web_port], PORT_RELEASE_TIMEOUT)
    return {"case": "auto-prefers-web", "ok": True, "log": str(log)}


def run_web_failure(powershell: str, ps1: Path, package: Path, root: Path) -> dict:
    log_root = root / "web-failure-logs"
    llama_port, web_port = free_ports(2)
    env = base_env(log_root)
    env["MYAI_WEB_START_TIMEOUT"] = "0"
    sentinels = [Path(env["MYAI_WORKSPACE"]) / name for name in ("myai-read-check.txt", "myai-rg-check.txt")]
    for path in sentinels:
        path.write_bytes(b"existing user data")
    env["MYAI_PORT"] = str(llama_port)
    env["MYAI_WEB_PORT"] = str(web_port)
    proc = subprocess.Popen(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        cwd=str(package), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        log = wait_for_log(proc, log_root, "error=OPENCODE_WEB_FAILED", START_TIMEOUT)
        if proc.wait(timeout=STOP_TIMEOUT) == 0:
            raise RuntimeError("Launcher reported success after Web failure")
        text = read_log(log)
        for needle in ("workspace_source=env", "web_ui_failed"):
            if needle not in text:
                raise RuntimeError(f"{needle} missing from fallback launcher log:\n{text[-4000:]}")
        if "web_ui_ready" in text or "ui_mode=cli" in text or "web_ui_fallback_cli" in text:
            raise RuntimeError(f"Unexpected UI after Web failure:\n{text[-4000:]}")
    finally:
        if proc.poll() is None:
            stop_tree(proc)
    if any(path.read_bytes() != b"existing user data" for path in sentinels):
        raise RuntimeError("Launcher changed existing workspace files")
    wait_ports_free([llama_port, web_port], PORT_RELEASE_TIMEOUT)
    return {"case": "web-failure-exits", "ok": True, "log": str(log)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    args = parser.parse_args()

    if sys.platform != "win32":
        print("launcher_windows_smoke supports Windows only", file=sys.stderr)
        return 2

    package = Path(args.package).resolve()
    ps1 = package / "MyAI.ps1"
    if not ps1.is_file():
        raise RuntimeError(f"Windows launcher not found: {ps1}")
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        raise RuntimeError("powershell executable not found")

    results = []
    with tempfile.TemporaryDirectory(prefix="myai-win-launcher-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        for case in (run_auto_prefers_web, run_web_failure):
            print(f"== {case.__name__}", flush=True)
            result = case(powershell, ps1, package, root)
            results.append(result)
            print(f"ok: {result['case']}", flush=True)
    print(f"windows launcher smoke passed: {len(results)} cases", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
