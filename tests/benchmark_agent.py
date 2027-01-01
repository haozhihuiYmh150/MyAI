#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import benchmark as bench
from myai_context import choose_context, read_model_context

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "callchain"
TASKS = [
    {
        "name": "read",
        "prompt": "Use the read tool to read entry.py in the current directory. Reply with the file content and nothing else.",
        "required_tools": ["read"],
        "must": ["def main", "load_project"],
    },
    {
        "name": "grep",
        "prompt": "Use the grep tool to find where load_project is defined in the current directory. Reply with the file name and function name and nothing else.",
        "required_tools": ["grep"],
        "must": ["service.py", "load_project"],
    },
    {
        "name": "callchain",
        "prompt": "Trace how main() in entry.py reaches read_settings(). List the functions in call order and the files they are in. Do not modify any files.",
        "required_tools": [],
        "must": ["main", "load_project", "read_settings"],
    },
]


def opencode_environment(root: Path, runtime_root: Path) -> dict[str, str]:
    home = root / "home"
    for subdir in (".config", ".local/share", ".cache", ".local/state", "AppData/Roaming", "AppData/Local"):
        (home / subdir).mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for key in list(env):
        if key == "OPENCODE" or key.startswith("OPENCODE_"):
            env.pop(key, None)
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
        env.pop(key, None)
    rg = bench.find_binary(runtime_root / "runtime" / "rg", {"rg", "rg.exe"})
    office_python = runtime_root / "runtime" / "office-python" / "python"
    office_ready = (office_python / "bin" / "python3").is_file() or (office_python / "python.exe").is_file()
    path_entries = [str(rg.parent)]
    if office_ready:
        path_entries.append(str(office_python / "bin") if (office_python / "bin").is_dir() else str(office_python))
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData/Roaming"),
        "LOCALAPPDATA": str(home / "AppData/Local"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "PATH": os.pathsep.join(path_entries + [env.get("PATH", "")]),
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
    })
    guide = runtime_root / "runtime" / "office-python" / "AGENTS.md"
    config_dir = home / ".config" / "opencode"
    config_dir.mkdir(parents=True, exist_ok=True)
    if guide.is_file():
        shutil.copyfile(guide, config_dir / "AGENTS.md")
    return env


def write_workspace(root: Path, port: int, context: int) -> Path:
    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    for path in FIXTURE_DIR.iterdir():
        if path.is_file():
            shutil.copyfile(path, workspace / path.name)
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "llama.cpp": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "MyAI local benchmark",
                "options": {"baseURL": f"http://127.0.0.1:{port}/v1"},
                "models": {
                    "local-bench-model": {
                        "name": "MyAI-9B",
                        "limit": {"context": context, "output": min(4096, max(256, context // 4))},
                    }
                },
            }
        },
        "model": "llama.cpp/local-bench-model",
        "small_model": "llama.cpp/local-bench-model",
        "enabled_providers": ["llama.cpp"],
        "permission": {"*": "deny", "read": "allow", "grep": "allow", "external_directory": "deny"},
    }
    (workspace / "opencode.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return workspace


def event_summary(events: list[dict]) -> tuple[str, list[str], dict]:
    text_parts: list[str] = []
    tools: list[str] = []
    usage = {
        "steps": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    for event in events:
        event_type = event.get("type")
        part = event.get("part") or {}
        if event_type == "text":
            text = str(part.get("text") or "")
            if text:
                text_parts.append(text)
        elif event_type == "tool_use":
            state = part.get("state") or {}
            if state.get("status") == "completed" and part.get("tool"):
                tools.append(str(part["tool"]))
        elif event_type == "step_finish":
            tokens = part.get("tokens") or {}
            cache = tokens.get("cache") or {}
            usage["steps"] += 1
            usage["input_tokens"] += int(tokens.get("input") or 0)
            usage["output_tokens"] += int(tokens.get("output") or 0)
            usage["reasoning_tokens"] += int(tokens.get("reasoning") or 0)
            usage["cache_read_tokens"] += int(cache.get("read") or 0)
            usage["cache_write_tokens"] += int(cache.get("write") or 0)
    return "".join(text_parts), tools, usage


def run_opencode(opencode: Path, workspace: Path, env: dict[str, str], prompt: str, timeout: int) -> tuple[list[dict], int]:
    command = [
        str(opencode), "run", "--pure", "--auto", "--format", "json",
        "--model", "llama.cpp/local-bench-model", prompt,
    ]
    started = time.monotonic()
    result = subprocess.run(
        command,
        cwd=workspace,
        env={**env, "PWD": str(workspace)},
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    wall_ms = int((time.monotonic() - started) * 1000)
    if result.returncode != 0:
        raise RuntimeError(f"OpenCode exited {result.returncode}: {result.stderr[-1000:]}")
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
        raise RuntimeError("OpenCode emitted an error event")
    return events, wall_ms


def start_server(
    server: Path,
    model: Path,
    draft: Path | None,
    alias: str,
    backend: str,
    gpu_index: int | None,
    threads: int,
    kv_type: str,
    spec_type: str | None,
    spec_n: str,
    port: int,
    log_path: Path | None = None,
    metrics: bool = False,
):
    ngl = "auto" if backend == "gpu" else "0"
    fit = "on" if backend == "gpu" else "off"
    context_limit = choose_context(read_model_context(model), override=os.environ.get("MYAI_CONTEXT"))
    cmd = [
        str(server), "-m", str(model), "--alias", alias, "-np", "1",
        "-ngl", ngl, "--fit", fit, "-t", str(threads),
    ]
    # b11418: explicit -c 0 pins training context before --fit can fit all GPU layers.
    if context_limit or backend == "cpu":
        cmd += ["-c", str(context_limit)]
    if kv_type and kv_type != "f16":
        cmd += ["-ctk", kv_type, "-ctv", kv_type]
    if spec_type:
        cmd += ["--spec-type", spec_type, "--spec-draft-n-max", spec_n]
    if draft:
        cmd += ["--spec-draft-model", str(draft)]
    if metrics:
        cmd.append("--metrics")
    cmd += ["--host", "127.0.0.1", "--port", str(port)]
    env = bench.configure_lib_env(server)
    if backend == "gpu" and gpu_index is not None:
        env["CUDA_VISIBLE_DEVICES"] = str(gpu_index)
    elif backend == "cpu":
        env.pop("CUDA_VISIBLE_DEVICES", None)
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_bytes(b"")
        log_file_path = log_path
        log_handle = log_file_path.open("wb")
        log_path.with_suffix(".command.json").write_text(json.dumps({
            "command": cmd,
            "cwd": str(server.parent),
            "backend": backend,
            "threads": threads,
            "context": context_limit,
            "fit": fit,
            "kv_cache_type": kv_type,
            "spec_type": spec_type,
            "spec_n": spec_n,
        }, indent=2) + "\n", encoding="utf-8")
    else:
        log_file = tempfile.NamedTemporaryFile(prefix="myai-agent-bench-", suffix=".log", delete=False)
        log_file_path = Path(log_file.name)
        log_handle = log_file
    process = subprocess.Popen(
        cmd,
        cwd=str(server.parent),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    log_handle.close()
    sampler = bench.ResourceSampler(process.pid, gpu_index if backend == "gpu" else None)
    sampler.start()
    try:
        started = time.monotonic()
        deadline = started + 240
        ready = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"llama-server exited with code {process.returncode}")
            try:
                if '"status":"ok"' in bench.http_get(f"http://127.0.0.1:{port}/health").replace(" ", ""):
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if not ready:
            raise RuntimeError("llama-server health check timed out")
        server_ready_ms = int((time.monotonic() - started) * 1000)
        props = json.loads(bench.http_get(f"http://127.0.0.1:{port}/props", timeout=5))
        context = (props.get("default_generation_settings") or {}).get("n_ctx")
        if not isinstance(context, int) or context <= 0:
            raise RuntimeError("llama-server returned invalid context")
        if log_path is not None:
            command_path = log_path.with_suffix(".command.json")
            metadata = json.loads(command_path.read_text(encoding="utf-8"))
            metadata["context"] = context
            command_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        return process, sampler, server_ready_ms, context
    except Exception:
        sampler.stop()
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if log_path is None:
            log_file_path.unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--output", default="benchmark-agent.json")
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--backend", choices=("cpu", "gpu", "auto"), default="cpu")
    parser.add_argument("--gpu-index", type=int, default=None)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--task-timeout", type=int, default=1200)
    args = parser.parse_args()

    package = Path(args.package).resolve()
    env_map = bench.read_env(package / "runtime.env")
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    package_name = manifest.get("package") or package.name
    runtime_root = bench.locate_runtime(package, env_map, args.runtime_dir)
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
    gpus = bench.detect_nvidia_gpus()
    backend = args.backend
    gpu_index = args.gpu_index
    if backend == "auto":
        min_vram = float(os.environ.get("MYAI_MIN_VRAM_GB", "8"))
        candidates = [gpu for gpu in gpus if gpu["vram_free_gb"] >= min_vram]
        backend = "gpu" if candidates and (runtime_root / "runtime" / "llama-cuda").is_dir() else "cpu"
    if backend == "gpu":
        if gpu_index is None and gpus:
            gpu_index = max(gpus, key=lambda gpu: gpu["vram_free_gb"])["index"]
        server_path = bench.find_server(runtime_root, "gpu")
    else:
        gpu_index = None
        server_path = bench.find_server(runtime_root, "cpu")
    opencode = bench.find_binary(runtime_root / "runtime" / "opencode", {"opencode", "opencode.exe"})

    runs: list[dict] = []
    try:
        for _ in range(max(1, args.runs)):
            with tempfile.TemporaryDirectory(prefix="myai-agent-bench-") as temporary:
                root = Path(temporary)
                port = bench.free_port()
                process = None
                sampler = None
                try:
                    process, sampler, server_ready_ms, context = start_server(
                        server=server_path,
                        model=model,
                        draft=draft,
                        alias=alias,
                        backend=backend,
                        gpu_index=gpu_index,
                        threads=threads,
                        kv_type=kv_type,
                        spec_type=spec_type,
                        spec_n=spec_n,
                        port=port,
                    )
                    workspace = write_workspace(root, port, context)
                    env = opencode_environment(root, runtime_root)
                    task_results = []
                    for task in TASKS:
                        try:
                            events, wall_ms = run_opencode(
                                opencode, workspace, env, task["prompt"], args.task_timeout
                            )
                            text, tools, usage = event_summary(events)
                            must = task["must"]
                            required_tools = task["required_tools"]
                            correct = all(value in text for value in must) and all(tool in tools for tool in required_tools)
                            task_results.append({
                                "name": task["name"],
                                "wall_ms": wall_ms,
                                "correct": correct,
                                "tool_calls": len(tools),
                                "tools": sorted(set(tools)),
                                "usage": usage,
                            })
                        except Exception as exc:
                            task_results.append({
                                "name": task["name"],
                                "wall_ms": None,
                                "correct": False,
                                "tool_calls": None,
                                "tools": [],
                                "error": str(exc)[-1000:],
                            })
                    sampler.stop()
                    runs.append({
                        "server_ready_ms": server_ready_ms,
                        "context_tokens": context,
                        "peak_rss_gb": round(sampler.peak_rss_bytes / (1024 ** 3), 2),
                        "peak_vram_gb": round(sampler.peak_vram_mb / 1024, 2) if backend == "gpu" else None,
                        "tasks": task_results,
                    })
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
    except Exception as exc:
        print(f"agent benchmark failed: {exc}", file=sys.stderr, flush=True)
        return 1

    machine = bench.hardware_report(package)
    selected_gpu = next((gpu for gpu in gpus if gpu["index"] == gpu_index), None)
    if selected_gpu is None and gpus:
        selected_gpu = gpus[0]
    task_summary = []
    for name in [task["name"] for task in TASKS]:
        entries = [task for run in runs for task in run["tasks"] if task["name"] == name]
        walls = [entry["wall_ms"] for entry in entries if isinstance(entry.get("wall_ms"), (int, float))]
        task_summary.append({
            "name": name,
            "wall_ms": statistics.median(walls) if walls else None,
            "correct": sum(1 for entry in entries if entry.get("correct")) if entries else 0,
            "runs": len(entries),
        })
    peak_rss = [run["peak_rss_gb"] for run in runs if isinstance(run.get("peak_rss_gb"), (int, float))]
    peak_vram = [run["peak_vram_gb"] for run in runs if isinstance(run.get("peak_vram_gb"), (int, float))]
    result = {
        "schema": 1,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "package": package_name,
        "variant": "DFlash" if "dflash" in package_name.lower() else "Standard",
        "os": f"{platform.system()} {platform.release()}",
        "cpu_model": machine.get("cpu", {}).get("model"),
        "logical_cores": machine.get("cpu", {}).get("logical_cores"),
        "ram_total_gb": machine.get("dram_gb"),
        "ram_peak_gb": max(peak_rss) if peak_rss else None,
        "gpu_model": selected_gpu["name"] if selected_gpu else None,
        "vram_total_gb": selected_gpu["vram_total_gb"] if selected_gpu else None,
        "vram_peak_gb": max(peak_vram) if peak_vram else None,
        "backend": backend,
        "requested_backend": args.backend,
        "threads": threads,
        "tasks": task_summary,
        "runs": runs,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
