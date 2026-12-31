#!/usr/bin/env python3
"""Run a real CPU/GPU llama.cpp and OpenCode smoke test without external packages."""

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
import traceback
import uuid
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from hardware import report, runtime_limits, select_model
from myai_context import choose_context, read_model_context

FIXTURE_NAME = "notes-4f7c.txt"
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / FIXTURE_NAME
FIXTURE_CONTENT = FIXTURE_PATH.read_text(encoding="utf-8")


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
    elapsed = max(time.monotonic() - started, 0.001)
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


def cudart_library_dirs(root: Path) -> list[Path]:
    dirs = {
        path.parent
        for path in root.rglob("*")
        if path.is_file() and (path.name.startswith("libcudart.so") or path.name.lower().startswith("cudart64_"))
    }
    return sorted(dirs)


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
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def wait_until_ready(base_url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 180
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


def opencode_environment(root: Path) -> dict[str, str]:
    home = root / "home"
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
    })
    return env


def write_opencode_workspace(root: Path, port: int, context: int) -> Path:
    workspace = root / "workspace"
    workspace.mkdir()
    shutil.copyfile(FIXTURE_PATH, workspace / FIXTURE_NAME)
    (workspace / "opencode.json").write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "llama.cpp": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "llama-server local",
                "options": {"baseURL": f"http://127.0.0.1:{port}/v1"},
                "models": {
                    "local-smoke-model": {
                        "name": "Local smoke model",
                        "limit": {"context": context, "output": 1024},
                    }
                },
            }
        },
        "model": "llama.cpp/local-smoke-model",
        "small_model": "llama.cpp/local-smoke-model",
        "permission": {"*": "deny", "read": "allow", "external_directory": "deny"},
    }, indent=2) + "\n", encoding="utf-8")
    return workspace


def write_text(path: Path, content: str | bytes | None) -> None:
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content or "", encoding="utf-8", errors="replace")


def run_opencode(
    opencode: Path,
    workspace: Path,
    env: dict[str, str],
    prompt: str,
    timeout: int = 1200,
    session: Path | None = None,
    label: str = "opencode",
) -> list[dict]:
    if os.name == "nt":
        from myai_web_check import run_web
        return run_web(opencode, workspace, env, prompt, session=session or workspace,
                       label=label, model="local-smoke-model", timeout=timeout)
    command = [str(opencode), "run", "--pure", "--auto", "--format", "json",
               "--model", "llama.cpp/local-smoke-model", "--title", f"myai-smoke-{label}"]
    if os.environ.get("MYAI_DEBUG"):
        command.extend(("--print-logs", "--log-level", "DEBUG"))
    command.append(prompt)
    started = time.monotonic()
    try:
        result = subprocess.run(
            command,
            cwd=workspace,
            env={**env, "PWD": str(workspace)},
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        elapsed = time.monotonic() - started
        if session is not None:
            write_text(session / f"{label}-timeout.stdout.log", error.stdout)
            write_text(session / f"{label}-timeout.stderr.log", error.stderr)
        out = error.stdout.decode("utf-8", "replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
        err = error.stderr.decode("utf-8", "replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
        print(f"OPENCODE_{label.upper()}_TIMEOUT wall_s={elapsed:.3f} timeout_s={timeout}", file=sys.stderr, flush=True)
        if out:
            print(f"OPENCODE_{label.upper()}_PARTIAL_STDOUT=" + out[-4000:], file=sys.stderr, flush=True)
        if err:
            print(f"OPENCODE_{label.upper()}_STDERR=" + err[-4000:], file=sys.stderr, flush=True)
        raise TimeoutError(f"OpenCode {label} timed out after {timeout}s") from error
    elapsed = time.monotonic() - started
    if session is not None:
        write_text(session / f"{label}.stdout.log", result.stdout)
        write_text(session / f"{label}.stderr.log", result.stderr)
    if result.returncode != 0:
        print(f"OPENCODE_{label.upper()}_EXIT={result.returncode} wall_s={elapsed:.3f}", file=sys.stderr, flush=True)
        print(f"OPENCODE_{label.upper()}_STDOUT=" + result.stdout[-4000:], file=sys.stderr, flush=True)
        print(f"OPENCODE_{label.upper()}_STDERR=" + result.stderr[-4000:], file=sys.stderr, flush=True)
        raise RuntimeError(f"OpenCode {label} failed (exit {result.returncode})")
    events = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if any(event.get("type") == "error" for event in events):
        raise RuntimeError(f"OpenCode {label} emitted an error event")
    return events


def opencode_text(events: list[dict]) -> str:
    parts = []
    for event in events:
        if event.get("type") == "text":
            text = (event.get("part") or {}).get("text") or ""
            if text:
                parts.append(text)
    return "".join(parts)




def opencode_usage(events: list[dict]) -> dict:
    totals = {
        "steps": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    for event in events:
        if event.get("type") != "step_finish":
            continue
        tokens = (event.get("part") or {}).get("tokens") or {}
        cache = tokens.get("cache") or {}
        totals["steps"] += 1
        totals["input_tokens"] += int(tokens.get("input") or 0)
        totals["output_tokens"] += int(tokens.get("output") or 0)
        totals["reasoning_tokens"] += int(tokens.get("reasoning") or 0)
        totals["cache_read_tokens"] += int(cache.get("read") or 0)
        totals["cache_write_tokens"] += int(cache.get("write") or 0)
    return totals


def normalized(text: str) -> str:
    return " ".join(text.strip().split())


def main(session: Path) -> int:
    manifest_path = Path(__file__).resolve().parents[1] / "packaging/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=manifest["llama_cpp"]["artifacts"])
    parser.add_argument("--available-models", default="ornith-9b-q4", help="Comma-separated packaged model profiles")
    parser.add_argument("--model-cache", default=os.environ.get("MYAI_MODEL_CACHE", ""))
    parser.add_argument("--offline-archives", nargs=2, type=Path, metavar=("LLAMA", "OPENCODE"),
                        help="Use local archives and require a cached model; never download")
    parser.add_argument("--ngl", type=int, default=None)
    parser.add_argument("--kv-cache-type", default="q8_0", choices=("f16", "q8_0", "q4_0"))
    args = parser.parse_args()
    available_models = {name for name in args.available_models.split(",") if name}
    unknown = available_models - set(manifest["models"])
    if unknown:
        raise ValueError(f"Unknown model profiles: {sorted(unknown)}")
    llama = manifest["llama_cpp"]["artifacts"][args.target]
    cli_target = ("ubuntu-x64" if args.target.startswith("ubuntu") else
                  "windows-x64-cpu" if args.target.startswith("windows") else args.target)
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
    cpu_mode = args.ngl == 0 or (args.ngl is None and "cuda" not in args.target)
    profiles = manifest["models"]
    if cpu_mode:
        profiles = {name: dict(p, min_vram_gb=0, min_dram_gb=p["cpu_min_dram_gb"])
                    for name, p in profiles.items()}
    model_name = select_model(hardware, profiles, available_models)
    if summary:
        with open(summary, "a", encoding="utf-8") as output:
            print(f"## Smoke checks: `{model_name}`\n", file=output)
    gguf = manifest["models"][model_name]
    spec_args = []
    if gguf.get("spec_type"):
        spec_args = ["--spec-type", gguf["spec_type"], "--spec-draft-n-max", str(gguf.get("spec_draft_n_max", 3))]
    limits = runtime_limits(hardware, gguf)
    if os.environ.get("MYAI_THREADS"):
        limits["threads"] = int(os.environ["MYAI_THREADS"])
    ngl = (0 if cpu_mode else limits["gpu_layers"]) if args.ngl is None else args.ngl
    (session / "selection.json").write_text(json.dumps({
        "available_models": sorted(available_models),
        "selected_model": model_name,
        "filename": gguf["filename"],
        "runtime_limits": limits,
        "gpu_layers": ngl,
        "kv_cache_type": args.kv_cache_type,
        "spec_type": gguf.get("spec_type"),
    }, indent=2) + "\n", encoding="utf-8")
    (session / "versions.json").write_text(json.dumps({
        "llama_cpp": manifest["llama_cpp"]["version"],
        "opencode": manifest["opencode"]["version"],
    }, indent=2) + "\n", encoding="utf-8")
    cli = manifest["opencode"]["artifacts"][cli_target]
    version = manifest["opencode"]["version"]

    with tempfile.TemporaryDirectory(prefix="myai-real-smoke-") as temporary:
        root = Path(temporary)
        llama_archive = root / llama["filename"]
        llama_root = root / "llama"
        cached = Path(args.model_cache) / gguf["filename"] if args.model_cache else None
        model = cached.resolve() if cached and cached.is_file() else root / gguf["filename"]

        def event(status):
            with (session / "launcher.log").open("a", encoding="utf-8") as output:
                print(status, file=output)
            print(status, flush=True)
            if summary and (status.endswith("_ok") or status.startswith("context_tokens=")):
                with open(summary, "a", encoding="utf-8") as output:
                    print(f"- `{status}`", file=output)

        stage_timings = {}

        def stage(name: str, started: float) -> None:
            elapsed = time.perf_counter() - started
            stage_timings[name] = round(elapsed, 3)
            print(f"timing_{name}={elapsed:.3f}s", flush=True)

        archive = root / cli["filename"]
        stage_started = time.perf_counter()
        if args.offline_archives:
            llama_archive, archive = args.offline_archives
            if not model.is_file():
                raise RuntimeError("Offline model missing")
        else:
            event("llama_download")
            download(llama["url"], llama_archive)
        verify(llama_archive, llama["sha256"])
        extract(llama_archive, llama_root)
        if llama.get("cudart"):
            cudart = llama["cudart"]
            cudart_archive = root / cudart["filename"]
            if args.offline_archives:
                cudart_archive = Path(args.offline_archives[0]).with_name(cudart["filename"])
            else:
                event("cudart_download")
                download(cudart["url"], cudart_archive)
            verify(cudart_archive, cudart["sha256"])
            extract(cudart_archive, llama_root)
        server = find_binary(llama_root, "llama-server")
        stage("llama_prepare", stage_started)

        stage_started = time.perf_counter()
        event("model_check")
        if not args.offline_archives and not model.exists():
            event("model_download")
            download(f"https://huggingface.co/{gguf['repository']}/resolve/{gguf['revision']}/{model.name}", model)
        verify(model, gguf["sha256"])
        stage("model_prepare", stage_started)

        event("server_start")
        stage_started = time.perf_counter()
        port = free_port()
        env = opencode_environment(root)
        if ngl != 0 and limits["gpu_index"] is not None:
            env["CUDA_VISIBLE_DEVICES"] = str(limits["gpu_index"])
        if llama.get("cudart"):
            cudart_dirs = cudart_library_dirs(llama_root)
            if cudart_dirs:
                key = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
                env[key] = os.pathsep.join([*(str(d) for d in cudart_dirs), env.get(key, "")]).strip(os.pathsep)
        server_log = session / "llama-server.log"
        server_output = server_log.open("wb")
        kv_args = [] if args.kv_cache_type == "f16" else ["-ctk", args.kv_cache_type, "-ctv", args.kv_cache_type]
        context_limit = choose_context(read_model_context(model), override=os.environ.get("MYAI_CONTEXT"))
        try:
            process = subprocess.Popen(
                [str(server), "-m", str(model), "--alias", "local-smoke-model", "-c", str(context_limit), "-np", "1",
                 "-ngl", str(ngl), "-t", str(limits["threads"]), *kv_args, *spec_args,
                 "--host", "127.0.0.1", "--port", str(port)],
                cwd=server.parent, env=env, stdout=server_output, stderr=subprocess.STDOUT,
            )
        except Exception:
            server_output.close()
            raise
        try:
            base_url = f"http://127.0.0.1:{port}"
            wait_until_ready(base_url, process)
            stage("llama_server_ready", stage_started)
            event("server_ready")
            # Use the effective per-slot context, not the total KV pool size.
            context = request_json(f"{base_url}/props")["default_generation_settings"]["n_ctx"]
            if type(context) is not int or context <= 0:
                raise RuntimeError("Invalid llama-server context size")
            event(f"context_tokens={context}")
            perf = {
                "model": model_name,
                "context_tokens": context,
                "kv_cache_type": args.kv_cache_type,
                "spec_type": gguf.get("spec_type"),
                "llama_cpp_version": manifest["llama_cpp"]["version"],
                "stage_timings": stage_timings,
                "requests": [],
            }
            stage_started = time.perf_counter()
            response = request_json(
                f"{base_url}/v1/chat/completions",
                {
                    "model": "local-smoke-model",
                    "messages": [{"role": "user", "content": "Reply with a short greeting."}],
                    "max_tokens": 1024,
                    "temperature": 0,
                },
                timeout=600,
            )
            direct_wall = time.perf_counter() - stage_started
            stage("direct_api_warmup", stage_started)
            completion = response.get("choices", [{}])[0].get("message", {}).get("content") or ""
            if not completion.strip():
                raise RuntimeError("Empty completion")
            usage = response.get("usage") or {}
            api_timings = response.get("timings") or {}
            direct_perf = {
                "kind": "direct_api_warmup",
                "wall_seconds": round(direct_wall, 3),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "prompt_tokens_per_second": api_timings.get("prompt_per_second"),
                "decode_tokens_per_second": api_timings.get("predicted_per_second"),
                "prompt_ms": api_timings.get("prompt_ms"),
                "decode_ms": api_timings.get("predicted_ms"),
            }
            perf["requests"].append(direct_perf)
            print(
                "direct_api_perf: "
                f"wall_s={direct_wall:.3f} prompt_tokens={direct_perf['prompt_tokens']} "
                f"completion_tokens={direct_perf['completion_tokens']} "
                f"prompt_tokens_per_second={direct_perf['prompt_tokens_per_second']} "
                f"decode_tokens_per_second={direct_perf['decode_tokens_per_second']}",
                flush=True,
            )
            choices = response.get("choices") or []
            content = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
            if not content.strip():
                raise RuntimeError("Empty completion")
            event("completion_ok")

            event("opencode_check")
            stage_started = time.perf_counter()
            if not args.offline_archives:
                download(f"https://github.com/anomalyco/opencode/releases/download/v{version}/{archive.name}", archive)
            verify(archive, cli["sha256"])
            extract(archive, root / "cli")
            opencode = find_binary(root / "cli", "opencode")
            actual = subprocess.check_output([str(opencode), "--version"], cwd=root, env=env, timeout=30,
                                             stderr=subprocess.DEVNULL, text=True).strip()
            if actual != version:
                raise RuntimeError("OpenCode version mismatch")
            stage("opencode_prepare", stage_started)
            event("opencode_version_ok")

            workspace = write_opencode_workspace(root, port, context)
            stage_started = time.perf_counter()
            try:
                message_events = run_opencode(
                    opencode, workspace, env,
                    "Reply with exactly the word BANANA and nothing else.",
                    session=session,
                    label="message",
                )
            except Exception:
                if os.environ.get("MYAI_DEBUG"):
                    print("LLAMA_SERVER_LOG=" + server_log.read_text(errors="replace")[-12000:], file=sys.stderr)
                raise
            message_wall = time.perf_counter() - stage_started
            stage("opencode_message", stage_started)
            message_usage = opencode_usage(message_events)
            message_perf = {
                "kind": "opencode_message",
                "wall_seconds": round(message_wall, 3),
                **message_usage,
                "output_tokens_per_second": round(message_usage["output_tokens"] / message_wall, 3) if message_wall else None,
            }
            perf["requests"].append(message_perf)
            print(
                "opencode_message_perf: "
                f"wall_s={message_wall:.3f} steps={message_usage['steps']} "
                f"input_tokens={message_usage['input_tokens']} output_tokens={message_usage['output_tokens']} "
                f"reasoning_tokens={message_usage['reasoning_tokens']} "
                f"cache_read_tokens={message_usage['cache_read_tokens']} "
                f"output_tokens_per_second={message_perf['output_tokens_per_second']}",
                flush=True,
            )
            message_text = normalized(opencode_text(message_events))
            if not message_text:
                raise RuntimeError("Empty OpenCode response")
            if os.environ.get("MYAI_DEBUG"):
                print(f"message_text={message_text!r}", file=sys.stderr)
            if message_text != "BANANA":
                raise RuntimeError("OpenCode message response mismatch")
            event("opencode_message_ok")

            stage_started = time.perf_counter()
            tool_events = run_opencode(
                opencode, workspace, env,
                f"Use the read tool to read {FIXTURE_NAME} in the current directory. "
                "Then reply with exactly the file content and nothing else.",
                session=session,
                label="tool",
            )
            tool_wall = time.perf_counter() - stage_started
            stage("opencode_tool", stage_started)
            tool_usage = opencode_usage(tool_events)
            tool_perf = {
                "kind": "opencode_tool",
                "wall_seconds": round(tool_wall, 3),
                **tool_usage,
                "output_tokens_per_second": round(tool_usage["output_tokens"] / tool_wall, 3) if tool_wall else None,
            }
            perf["requests"].append(tool_perf)
            print(
                "opencode_tool_perf: "
                f"wall_s={tool_wall:.3f} steps={tool_usage['steps']} "
                f"input_tokens={tool_usage['input_tokens']} output_tokens={tool_usage['output_tokens']} "
                f"reasoning_tokens={tool_usage['reasoning_tokens']} "
                f"cache_read_tokens={tool_usage['cache_read_tokens']} "
                f"output_tokens_per_second={tool_perf['output_tokens_per_second']}",
                flush=True,
            )
            tool_parts = [
                event.get("part") or {}
                for event in tool_events
                if event.get("type") == "tool_use"
            ]
            read_parts = [part for part in tool_parts if part.get("tool") == "read"]
            if os.environ.get("MYAI_DEBUG"):
                print("tool_parts=" + repr([(p.get("tool"), (p.get("state") or {}).get("status")) for p in tool_parts]), file=sys.stderr)
            if not any((part.get("state") or {}).get("status") == "completed" for part in read_parts):
                raise RuntimeError("OpenCode read tool was not executed")
            tool_output = "\n".join(
                str((part.get("state") or {}).get("output") or "") for part in read_parts
            )
            if normalized(FIXTURE_CONTENT) not in normalized(tool_output):
                raise RuntimeError("OpenCode read tool output mismatch")
            reply = normalized(opencode_text(tool_events))
            if os.environ.get("MYAI_DEBUG"):
                print(f"reply={reply!r}", file=sys.stderr)
            if reply != normalized(FIXTURE_CONTENT):
                raise RuntimeError("OpenCode final reply mismatch")
            perf["stage_timings"] = stage_timings
            (session / "performance.json").write_text(json.dumps(perf, indent=2) + "\n", encoding="utf-8")
            event("opencode_tool_ok")
        finally:
            stop(process)
            event(f"server_exit={process.returncode}")
            if server_output != subprocess.DEVNULL:
                server_output.close()

        if process.poll() is None:
            raise RuntimeError("llama-server was not cleaned up")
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
        traceback.print_exc()
        print(f"error={type(error).__name__}: {error}", file=sys.stderr, flush=True)
        print(code, file=sys.stderr)
        try:
            (session / "error.json").write_text(json.dumps({
                "code": code,
                "error_type": type(error).__name__,
                "message": str(error),
            }, indent=2) + "\n", encoding="utf-8")
        except OSError:
            print("LOG_WRITE_FAILED", file=sys.stderr)
        for log_path in sorted(session.glob("*.log")):
            try:
                text = log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if text:
                print(f"--- {log_path.name} tail ---\n{text[-4000:]}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
