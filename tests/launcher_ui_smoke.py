#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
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
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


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


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_group(proc: subprocess.Popen) -> None:
    pgid = proc.pid
    try:
        os.killpg(pgid, 15)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None and not group_alive(pgid):
            return
        try:
            proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(pgid, 9)
    except ProcessLookupError:
        pass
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


def base_env(log_root: Path, fake_bin: Path, display: str | None) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("MYAI_") and key != "MYAI_RUNTIME_DIR":
            env.pop(key, None)
    workspace = log_root.parent / (log_root.name + "-workspace")
    workspace.mkdir(parents=True, exist_ok=True)
    env["MYAI_MIN_DRAM_GB"] = "8"
    env["MYAI_CPU_MIN_DRAM_GB"] = "0"
    env.setdefault("MYAI_THREADS", "2")
    env["MYAI_WORKSPACE"] = str(workspace)
    env["MYAI_LOG_ROOT"] = str(log_root)
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    env.pop("WAYLAND_DISPLAY", None)
    if display is None:
        env.pop("DISPLAY", None)
    else:
        env["DISPLAY"] = display
    return env


def make_fake_opener(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    opener = bin_dir / "xdg-open"
    opener.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    opener.chmod(0o755)
    return opener


def assert_no_error(log_root: Path) -> None:
    errors = list(log_root.glob("*/error.json"))
    if errors:
        raise RuntimeError(f"launcher wrote error.json: {errors[0].read_text(encoding='utf-8', errors='replace')}")


def run_web_preferred(launcher: Path, package: Path, root: Path) -> dict:
    log_root = root / "web-preferred-logs"
    fake_bin = root / "bin"
    make_fake_opener(fake_bin)
    llama_port, web_port = free_ports(2)
    env = base_env(log_root, fake_bin, ":0")
    env["MYAI_PORT"] = str(llama_port)
    env["MYAI_WEB_PORT"] = str(web_port)

    proc = subprocess.Popen(
        [str(launcher)], cwd=str(package), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        log = wait_for_log(proc, log_root, "ui_mode=web", START_TIMEOUT)
        text = read_log(log)
        if "web_ui_ready" not in text:
            raise RuntimeError(f"web_ui_ready missing from launcher log:\n{text[-4000:]}")
        if "web_ui_failed" in text:
            raise RuntimeError(f"unexpected web_ui_failed:\n{text[-4000:]}")
    finally:
        stop_group(proc)
    assert_no_error(log_root)
    wait_ports_free([llama_port, web_port], PORT_RELEASE_TIMEOUT)
    return {"case": "auto-prefers-web", "ok": True, "log": str(log)}


def run_cli_fallback(launcher: Path, package: Path, root: Path) -> dict:
    log_root = root / "cli-fallback-logs"
    fake_bin = root / "bin"
    make_fake_opener(fake_bin)
    llama_port, web_port = free_ports(2)
    env = base_env(log_root, fake_bin, ":0")
    env["MYAI_WEB_START_TIMEOUT"] = "0"
    sentinels = [Path(env["MYAI_WORKSPACE"]) / name for name in ("myai-read-check.txt", "myai-rg-check.txt")]
    for path in sentinels:
        path.write_bytes(b"existing user data")
    env["MYAI_PORT"] = str(llama_port)
    env["MYAI_WEB_PORT"] = str(web_port)

    proc = subprocess.Popen(
        [str(launcher)], cwd=str(package), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        log = wait_for_log(proc, log_root, "ui_mode=cli", START_TIMEOUT)
        text = read_log(log)
        for needle in ("web_ui_failed", "web_ui_fallback_cli", "ui_mode=cli"):
            if needle not in text:
                raise RuntimeError(f"{needle} missing from fallback launcher log:\n{text[-4000:]}")
        if "web_ui_ready" in text:
            raise RuntimeError(f"web unexpectedly became ready with timeout=0:\n{text[-4000:]}")
    finally:
        stop_group(proc)
    assert_no_error(log_root)
    wait_ports_free([llama_port, web_port], PORT_RELEASE_TIMEOUT)
    for path in sentinels:
        if path.read_bytes() != b"existing user data":
            raise RuntimeError(f"Launcher modified workspace file: {path.name}")
    return {"case": "web-failure-fallback-cli", "ok": True, "log": str(log)}


def run_skip_no_display(launcher: Path, package: Path, root: Path) -> dict:
    log_root = root / "no-display-logs"
    fake_bin = root / "bin"
    (llama_port,) = free_ports(1)
    env = base_env(log_root, fake_bin, None)
    env["MYAI_PORT"] = str(llama_port)

    proc = subprocess.Popen(
        [str(launcher)], cwd=str(package), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        log = wait_for_log(proc, log_root, "ui_mode=cli", START_TIMEOUT)
        text = read_log(log)
        for needle in ("web_ui_skipped_no_display", "ui_mode=cli"):
            if needle not in text:
                raise RuntimeError(f"{needle} missing from no-display launcher log:\n{text[-4000:]}")
        if "web_ui_ready" in text:
            raise RuntimeError(f"web unexpectedly started without display:\n{text[-4000:]}")
    finally:
        stop_group(proc)
    assert_no_error(log_root)
    wait_ports_free([llama_port], PORT_RELEASE_TIMEOUT)
    return {"case": "no-display-skips-web", "ok": True, "log": str(log)}


def run_picker_saves_workspace(launcher: Path, package: Path, root: Path) -> dict:
    log_root = root / "picker-logs"
    fake_bin = root / "picker-bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    target = root / "picked workspace"
    target.mkdir(parents=True, exist_ok=True)
    zenity = fake_bin / "zenity"
    zenity.write_text("#!/bin/sh\nprintf '%s\\n' \"$MYAI_FAKE_ZENITY_PICK\"\n", encoding="utf-8")
    zenity.chmod(0o755)
    env = base_env(log_root, fake_bin, ":0")
    env.pop("MYAI_WORKSPACE", None)
    env["MYAI_PICK_WORKSPACE"] = "1"
    env["MYAI_FAKE_ZENITY_PICK"] = str(target)
    workspace_file = package / "config" / "workspace"
    original = workspace_file.read_text(encoding="utf-8") if workspace_file.is_file() else None
    try:
        proc = subprocess.run(
            [str(launcher)], cwd=str(package), env=env,
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"set-workspace exited {proc.returncode}: {proc.stdout[-2000:]} {proc.stderr[-2000:]}")
        if not workspace_file.is_file():
            raise RuntimeError("set-workspace did not create config/workspace")
        saved = workspace_file.read_text(encoding="utf-8").strip()
        if saved != str(target):
            raise RuntimeError(f"unexpected saved workspace: {saved!r}")
        text = read_log(latest_log(log_root))
        if "workspace_saved" not in text:
            raise RuntimeError(f"workspace_saved missing from launcher log:\n{text[-4000:]}")
    finally:
        if original is None:
            workspace_file.unlink(missing_ok=True)
        else:
            workspace_file.write_text(original, encoding="utf-8")
    return {"case": "picker-saves-workspace", "ok": True, "log": str(latest_log(log_root))}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    args = parser.parse_args()

    if not sys.platform.startswith("linux"):
        print("launcher_ui_smoke currently supports Linux launchers only", file=sys.stderr)
        return 2

    package = Path(args.package).resolve()
    launcher = package / "MyAI.sh"
    if not launcher.is_file():
        raise RuntimeError(f"Linux launcher not found: {launcher}")

    results = []
    with tempfile.TemporaryDirectory(prefix="myai-launcher-ui-") as temporary:
        root = Path(temporary)
        for case in (run_picker_saves_workspace, run_web_preferred, run_cli_fallback, run_skip_no_display):
            print(f"== {case.__name__}", flush=True)
            result = case(launcher, package, root)
            results.append(result)
            print(f"ok: {result['case']}", flush=True)
    print(f"launcher ui smoke passed: {len(results)} cases", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
