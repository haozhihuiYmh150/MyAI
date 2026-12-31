#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench
import benchmark_agent as agent_bench


def read_package(package: Path, runtime_dir: str | None):
    env_map = bench.read_env(package / "runtime.env")
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    runtime_root = bench.locate_runtime(package, env_map, runtime_dir)
    model_root = package if (package / env_map["MYAI_MODEL_FILENAME"]).is_file() else package / "models"
    model = model_root / env_map["MYAI_MODEL_FILENAME"]
    draft = None
    draft_name = env_map.get("MYAI_SPEC_DRAFT_MODEL")
    if draft_name:
        draft = model_root / draft_name
    return {
        "env_map": env_map,
        "manifest": manifest,
        "runtime_root": runtime_root,
        "model": model,
        "draft": draft,
        "alias": env_map.get("MYAI_MODEL_ALIAS", "myai-ornith-9b-q4"),
        "kv_type": env_map.get("MYAI_KV_CACHE_TYPE", "q8_0"),
        "spec_type": env_map.get("MYAI_SPEC_TYPE"),
        "spec_n": env_map.get("MYAI_SPEC_DRAFT_N_MAX", "3"),
    }


def stop_process(process, sampler=None) -> None:
    if sampler is not None:
        sampler.stop()
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 1200):
    data = None
    headers = {"Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with bench.LOCAL_OPENER.open(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "replace")
    return json.loads(body) if body else None


def wait_opencode_web(process, url: str, timeout: int = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"opencode web exited with code {process.returncode}")
        try:
            body = bench.http_get(url + "/global/health", timeout=2)
            if "healthy" in body:
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("opencode web health check timed out")


def task_parts(result: dict) -> tuple[str, list[str]]:
    texts: list[str] = []
    tools: list[str] = []
    for part in result.get("parts") or []:
        if part.get("type") == "text":
            texts.append(str(part.get("text") or ""))
        elif part.get("type") == "tool":
            tool = part.get("tool") or part.get("name")
            if tool:
                tools.append(str(tool))
    return "".join(texts), tools


def run_api_tasks(base_url: str, workspace: Path, timeout: int) -> list[dict]:
    directory = urllib.parse.quote(str(workspace))
    results = []
    for task in agent_bench.TASKS:
        print(f"web_api_task_start name={task['name']}", flush=True)
        session = http_json("POST", f"{base_url}/session?directory={directory}", {"title": task["name"]})
        session_id = session["id"]
        started = time.monotonic()
        try:
            response = http_json(
                "POST",
                f"{base_url}/session/{session_id}/message?directory={directory}",
                {
                    "model": {"providerID": "llama.cpp", "modelID": "local-bench-model"},
                    "parts": [{"type": "text", "text": task["prompt"]}],
                },
                timeout=timeout,
            )
        except Exception as exc:
            elapsed = time.monotonic() - started
            raise RuntimeError(f"API task {task['name']} failed after {elapsed:.3f}s: {exc!r}") from exc
        wall_ms = int((time.monotonic() - started) * 1000)
        text, tools = task_parts(response or {})
        correct = all(value in text for value in task["must"])
        results.append({
            "name": task["name"],
            "wall_ms": wall_ms,
            "correct": correct,
            "tools": sorted(set(tools)),
            "text_chars": len(text),
        })
        print(f"web_api_task_done name={task['name']} wall_ms={wall_ms} correct={correct}", flush=True)
    return results


def run_ui_task(url: str, workspace: Path, timeout: int, output: Path) -> dict:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed; run `python -m pip install playwright`") from exc

    task = agent_bench.TASKS[0]
    screenshot = output.with_suffix(".png")
    failure_screenshot = output.with_name(output.stem + "-failure.png")
    started = time.monotonic()
    stage = "launch"
    print(f"web_ui_stage={stage}", flush=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        base = url.rstrip("/")

        def session_post(request) -> str:
            if request.method != "POST" or not request.url.startswith(base + "/"):
                return ""
            path = urllib.parse.urlsplit(request.url).path
            if re.fullmatch(r"/(?:api/)?session/?", path):
                return "create"
            if re.fullmatch(r"/(?:api/)?session/[^/]+/(?:prompt_async|prompt)/?", path):
                return "prompt"
            return ""

        def log_post(request, event: str) -> None:
            action = session_post(request)
            if action:
                print(f"web_ui_post={action} event={event} elapsed_s={time.monotonic() - started:.3f}", flush=True)

        page.on("request", lambda req: log_post(req, "sent"))
        page.on("response", lambda res: log_post(res.request, f"http_{res.status}"))
        page.on("requestfailed", lambda req: log_post(req, f"failed:{req.failure}"))
        try:
            stage = "goto_session"
            print(f"web_ui_stage={stage}", flush=True)
            directory = base64.urlsafe_b64encode(str(workspace).encode("utf-8")).decode("ascii").rstrip("=")
            session_url = f"{url.rstrip('/')}/{directory}/session"
            # OpenCode can hide the agent selector. Observe the workspace's own bootstrap request.
            def workspace_agents(response) -> bool:
                parsed = urllib.parse.urlsplit(response.url)
                if not response.url.startswith(base + "/") or parsed.path not in ("/agent", "/api/agent"):
                    return False
                directories = urllib.parse.parse_qs(parsed.query).get("directory", [])
                return any(Path(directory) == workspace for directory in directories)

            with page.expect_response(workspace_agents, timeout=60000) as agents:
                page.goto(session_url, wait_until="domcontentloaded", timeout=60000)
                stage = "wait_agent"
                print(f"web_ui_stage={stage}", flush=True)
            agent_response = agents.value
            if not agent_response.ok or not any(a.get("name") == "build" for a in agent_response.json()):
                raise RuntimeError(f"Build agent unavailable (HTTP {agent_response.status})")
            stage = "wait_prompt"
            print(f"web_ui_stage={stage}", flush=True)
            prompt_input = page.locator('[data-component="prompt-input"]')
            prompt_input.wait_for(state="visible", timeout=120000)
            # The editor can render before OpenCode has selected a model and agent.
            stage = "wait_model"
            print(f"web_ui_stage={stage}", flush=True)
            page.locator('[data-action="prompt-model"]').filter(has_text="MyAI-9B").wait_for(timeout=60000)
            prompt_input.click()
            prompt_input.fill(task["prompt"])
            stage = "submit_prompt"
            print(f"web_ui_stage={stage}", flush=True)
            submit = page.locator('[data-action="prompt-submit"]')
            with page.expect_response(
                lambda response: session_post(response.request) == "prompt",
                timeout=60000,
            ) as submitted:
                submit.click(timeout=30000)
            response = submitted.value
            if not response.ok:
                raise RuntimeError(f"Prompt submission returned HTTP {response.status}")
            print(f"web_ui_submitted status={response.status}", flush=True)
            stage = "wait_response"
            print(f"web_ui_stage={stage}", flush=True)
            page.get_by_text("def main", exact=False).first.wait_for(
                state="visible",
                timeout=timeout * 1000,
            )
            stage = "screenshot"
            print(f"web_ui_stage={stage}", flush=True)
            wall_ms = int((time.monotonic() - started) * 1000)
            page.screenshot(path=str(screenshot), full_page=True)
            print(f"web_ui_done wall_ms={wall_ms}", flush=True)
        except Exception as exc:
            elapsed = time.monotonic() - started
            for error in errors[-5:]:
                print(f"web_ui_pageerror={error[:500]}", flush=True)
            try:
                page.screenshot(path=str(failure_screenshot), full_page=True)
            except Exception:
                pass
            raise RuntimeError(f"UI task failed at stage={stage} after {elapsed:.3f}s: {exc!r}") from exc
        finally:
            browser.close()
    return {
        "name": task["name"],
        "wall_ms": wall_ms,
        "correct": True,
        "errors": errors,
        "screenshot": screenshot.name,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--output", default="web-smoke.json")
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--backend", choices=("cpu", "gpu", "auto"), default="cpu")
    parser.add_argument("--gpu-index", type=int, default=None)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--mode", choices=("api", "ui", "both"), default="api")
    parser.add_argument("--task-timeout", type=int, default=1200)
    parser.add_argument("--web-timeout", type=int, default=60)
    args = parser.parse_args()

    package = Path(args.package).resolve()
    info = read_package(package, args.runtime_dir)
    package_name = info["manifest"].get("package") or package.name
    threads = args.threads if args.threads is not None else int(os.environ.get("MYAI_THREADS", "2"))
    gpus = bench.detect_nvidia_gpus()
    backend = args.backend
    gpu_index = args.gpu_index
    if backend == "auto":
        min_vram = float(os.environ.get("MYAI_MIN_VRAM_GB", "8"))
        candidates = [gpu for gpu in gpus if gpu["vram_free_gb"] >= min_vram]
        backend = "gpu" if candidates and (info["runtime_root"] / "runtime" / "llama-cuda").is_dir() else "cpu"
    if backend == "gpu":
        if gpu_index is None and gpus:
            gpu_index = max(gpus, key=lambda gpu: gpu["vram_free_gb"])["index"]
        server_path = bench.find_server(info["runtime_root"], "gpu")
    else:
        gpu_index = None
        server_path = bench.find_server(info["runtime_root"], "cpu")
    opencode = bench.find_binary(info["runtime_root"] / "runtime" / "opencode", {"opencode", "opencode.exe"})
    if os.name != "nt":
        try:
            opencode.chmod(opencode.stat().st_mode | 0o111)
        except OSError:
            pass

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    diagnostics = output.parent / "web-smoke-diagnostics"
    shutil.rmtree(diagnostics, ignore_errors=True)
    diagnostics.mkdir(parents=True)
    result = {
        "schema": 1,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "package": package_name,
        "os": f"{platform.system()} {platform.release()}",
        "backend": backend,
        "threads": threads,
        "tasks": [],
        "ui": None,
    }
    phase = "init"
    started = time.monotonic()
    print(f"web_smoke_diagnostics={diagnostics}", flush=True)
    try:
        for mode in (("api",) if args.mode == "api" else ("ui",) if args.mode == "ui" else ("api", "ui")):
            with tempfile.TemporaryDirectory(prefix="myai-web-smoke-", ignore_cleanup_errors=True) as temporary:
                root = Path(temporary)
                workspace = (root / "workspace").resolve()
                workspace.mkdir()
                for path in agent_bench.FIXTURE_DIR.iterdir():
                    if path.is_file():
                        shutil.copyfile(path, workspace / path.name)
                port = bench.free_port()
                web_port = bench.free_port()
                llama_process = None
                sampler = None
                web_process = None
                try:
                    phase = f"{mode}:start_server"
                    print(f"web_smoke_phase={phase}", flush=True)
                    llama_process, sampler, _, context = agent_bench.start_server(
                        server=server_path,
                        model=info["model"],
                        draft=info["draft"],
                        alias=info["alias"],
                        backend=backend,
                        gpu_index=gpu_index,
                        threads=threads,
                        kv_type=info["kv_type"],
                        spec_type=info["spec_type"],
                        spec_n=info["spec_n"],
                        port=port,
                        log_path=diagnostics / f"llama-server-{mode}.log",
                    )
                    # Rewrite workspace config with the actual llama port.
                    phase = f"{mode}:write_workspace"
                    agent_bench.write_workspace(root, port, context)
                    env = agent_bench.opencode_environment(root, info["runtime_root"])
                    web_log = diagnostics / f"opencode-web-{mode}.log"
                    phase = f"{mode}:start_web"
                    print(f"web_smoke_phase={phase}", flush=True)
                    with web_log.open("wb") as log_handle:
                        web_process = subprocess.Popen(
                            [
                                str(opencode), "web", "--pure", "--hostname", "127.0.0.1",
                                "--port", str(web_port),
                            ],
                            cwd=str(workspace),
                            env={**env, "PWD": str(workspace)},
                            stdout=log_handle,
                            stderr=subprocess.STDOUT,
                        )
                    base_url = f"http://127.0.0.1:{web_port}"
                    phase = f"{mode}:wait_web"
                    wait_opencode_web(web_process, base_url, args.web_timeout)
                    if mode == "api":
                        phase = f"{mode}:api_tasks"
                        api_tasks = run_api_tasks(base_url, workspace, args.task_timeout)
                        result["api_tasks"] = api_tasks
                        result["tasks"] = api_tasks
                    else:
                        phase = f"{mode}:ui_task"
                        ui_task = run_ui_task(base_url, workspace, args.task_timeout, output)
                        result["ui"] = ui_task
                        result["tasks"] = [*(result.get("api_tasks") or []), ui_task]
                finally:
                    if web_process is not None:
                        stop_process(web_process)
                    stop_process(llama_process, sampler)
    except Exception as exc:
        result["failure"] = {
            "phase": phase,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "error_type": type(exc).__name__,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        traceback.print_exc()
        print(f"web smoke failed in phase={phase} after {result['failure']['elapsed_seconds']}s: {exc}", file=sys.stderr, flush=True)
        for log_path in sorted(diagnostics.glob("*.log")):
            try:
                text = log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if text:
                print(f"--- {log_path.name} tail ---\n{text[-4000:]}", file=sys.stderr, flush=True)
        return 1

    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2), flush=True)
    if any(not task.get("correct") for task in result.get("tasks") or []):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
