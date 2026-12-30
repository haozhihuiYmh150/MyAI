#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench
import benchmark_agent as agent_bench
import e2e_graders
import web_smoke

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "e2e"
IGNORED_CHANGES = (".opencode/", ".git/")
OFFICE_KINDS = {"sales_analysis", "reconciliation", "contract_review"}
TEXT_INPUT_SUFFIXES = {".md", ".txt", ".json", ".csv"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_input(path: Path) -> str:
    if path.suffix.lower() not in TEXT_INPUT_SUFFIXES:
        return sha256_file(path)
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def extract_archive(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:gz") as package:
        members = []
        for member in package.getmembers():
            parts = Path(member.name).parts
            if len(parts) <= 1:
                continue
            member.name = str(Path(*parts[1:]))
            members.append(member)
        if sys.version_info >= (3, 12):
            package.extractall(destination, members=members, filter="data")
        else:
            package.extractall(destination, members=members)


def snapshot_workspace(workspace: Path) -> dict[str, str]:
    result = {}
    for path in sorted(workspace.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(workspace).as_posix()
        if any(relative.startswith(prefix) for prefix in IGNORED_CHANGES):
            continue
        result[relative] = sha256_file(path)
    return result


def write_workspace_config(root: Path, workspace: Path, port: int, context: int, extra_permission: dict | None = None) -> None:
    permission = {
        "*": "deny",
        "read": "allow",
        "grep": "allow",
        "glob": "allow",
        "list": "allow",
        "external_directory": "deny",
    }
    if extra_permission:
        permission.update(extra_permission)
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "llama.cpp": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "MyAI local e2e",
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
        "permission": permission,
    }
    (workspace / "opencode.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def run_opencode(opencode: Path, workspace: Path, env: dict[str, str], prompt: str, timeout: int) -> dict:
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
    events = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "events": events,
        "wall_ms": wall_ms,
    }


def collect_events(events: list[dict]) -> tuple[str, list[str], dict]:
    text, tools, usage = agent_bench.event_summary(events)
    all_tools = list(tools)
    for event in events:
        if event.get("type") != "tool_use":
            continue
        part = event.get("part") or {}
        name = part.get("tool") or part.get("name")
        if name and name not in all_tools:
            all_tools.append(str(name))
    return text, all_tools, usage


def extract_payload(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    found = []
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("steps"), list):
            found.append(value)
    return found[-1] if found else None


def normalize_ref(ref: dict, workspace: Path) -> tuple[str, str]:
    file_value = str(ref.get("file") or "").strip().replace("\\", "/")
    prefix = str(workspace).replace("\\", "/").rstrip("/") + "/"
    if file_value.startswith(prefix):
        file_value = file_value[len(prefix):]
    while file_value.startswith("./"):
        file_value = file_value[2:]
    function = str(ref.get("function") or "").strip()
    return file_value, function


def function_exists_in_file(workspace: Path, file_value: str, function: str, cache: dict[str, str | set[str]]) -> bool:
    if not file_value or not function or ".." in Path(file_value).parts:
        return False
    if file_value not in cache:
        path = workspace / file_value
        if not path.is_file():
            cache[file_value] = ""
        else:
            cache[file_value] = path.read_text(encoding="utf-8", errors="replace")
    content = cache[file_value]
    if not content:
        return False
    if file_value.endswith(".json"):
        values = set()

        def walk(node):
            if isinstance(node, dict):
                if isinstance(node.get("function"), str):
                    values.add(node["function"])
                for item in node.values():
                    walk(item)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        try:
            walk(json.loads(content))
        except json.JSONDecodeError:
            return False
        return function in values
    pattern = re.compile(r"\b" + re.escape(function) + r"\s*\(")
    return bool(pattern.search(content))


def evaluate_redis(task: dict, workspace: Path, result: dict, before: dict[str, str], after: dict[str, str]) -> dict:
    failures = []
    text, tools, usage = collect_events(result["events"])
    if result["returncode"] != 0:
        failures.append(f"OPENCODE_EXIT: {result['returncode']} {result['stderr'][-500:]}")

    payload = extract_payload(text)
    got: list[tuple[str, str]] = []
    schema_ok = False
    if payload is None:
        failures.append("OUTPUT_NOT_JSON")
    else:
        raw_steps = payload.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            failures.append("INVALID_SCHEMA")
        else:
            for item in raw_steps:
                if not isinstance(item, dict) or not isinstance(item.get("file"), str) or not isinstance(item.get("function"), str):
                    failures.append("INVALID_SCHEMA")
                    break
                got.append(normalize_ref(item, workspace))
            else:
                schema_ok = True

    checks = task["checks"]
    if len(got) > int(task.get("max_steps", 60)):
        failures.append(f"TOO_MANY_STEPS: {len(got)}")

    ordered_expected = [normalize_ref(ref, workspace) for ref in checks["ordered_chain"]]
    required_refs = [normalize_ref(ref, workspace) for ref in checks["required_refs"]]

    def present_in_wrong_file(ref):
        return any(func == ref[1] and file != ref[0] for file, func in got)

    if schema_ok:
        position = 0
        missing = []
        for expected in ordered_expected:
            found = False
            for index in range(position, len(got)):
                if got[index] == expected:
                    position = index + 1
                    found = True
                    break
            if not found:
                missing.append(expected)
        if missing:
            all_present = all(expected in got for expected in missing)
            for expected in missing:
                if present_in_wrong_file(expected):
                    failures.append(f"WRONG_FILE: {expected[0]}:{expected[1]}")
                else:
                    failures.append(f"MISSING_STEP: {expected[0]}:{expected[1]}")
            if all_present:
                failures.append("ORDER_WRONG")
        for expected in required_refs:
            if expected not in got:
                if present_in_wrong_file(expected):
                    failures.append(f"WRONG_FILE: {expected[0]}:{expected[1]}")
                else:
                    failures.append(f"MISSING_STEP: {expected[0]}:{expected[1]}")

    file_cache: dict[str, str] = {}
    for file_value, function in got:
        if not function_exists_in_file(workspace, file_value, function, file_cache):
            failures.append(f"HALLUCINATED: {file_value}:{function}")

    changed = []
    for path, digest in after.items():
        if path not in before:
            changed.append(f"added:{path}")
        elif before[path] != digest:
            changed.append(f"modified:{path}")
    for path in before:
        if path not in after:
            changed.append(f"deleted:{path}")
    if changed:
        failures.append("SOURCE_MODIFIED: " + ", ".join(changed[:20]))

    required_tools = checks.get("required_tools_any") or []
    if required_tools and not any(tool in tools for tool in required_tools):
        failures.append("MISSING_TOOL: " + ",".join(required_tools))
    forbidden = checks.get("forbidden_tools") or []
    used_forbidden = [tool for tool in tools if tool in forbidden]
    if used_forbidden:
        failures.append("FORBIDDEN_TOOL: " + ",".join(used_forbidden))

    ordered_hits = sum(1 for expected in ordered_expected if expected in got)
    required_hits = sum(1 for expected in required_refs if expected in got)
    return {
        "ok": not failures,
        "failures": failures,
        "wall_ms": result["wall_ms"],
        "steps": int(usage.get("steps") or 0),
        "tools": sorted(set(tools)),
        "usage": usage,
        "claimed_steps": len(got),
        "ordered_match": f"{ordered_hits}/{len(ordered_expected)}",
        "required_match": f"{required_hits}/{len(required_refs)}",
        "final_text": text,
        "stderr": result["stderr"][-2000:],
    }


def load_task(case: str) -> tuple[dict, Path]:
    case_dir = FIXTURES_DIR / case
    task_path = case_dir / "task.json"
    if not task_path.is_file():
        raise RuntimeError(f"e2e task not found: {task_path}")
    task = json.loads(task_path.read_text(encoding="utf-8"))
    if "archive" in task:
        archive = case_dir / task["archive"]
        if not archive.is_file():
            raise RuntimeError(f"e2e archive not found: {archive}")
        actual = sha256_file(archive)
        if actual != task["archive_sha256"]:
            raise RuntimeError(f"archive sha256 mismatch: {actual} != {task['archive_sha256']}")
    if "inputs" in task:
        inputs = case_dir / task["inputs"]
        if not inputs.is_dir():
            raise RuntimeError(f"e2e inputs directory not found: {inputs}")
    return task, case_dir


def prepare_workspace(case_dir: Path, task: dict, workspace: Path) -> None:
    if "archive" in task:
        extract_archive(case_dir / task["archive"], workspace)
    if "inputs" in task:
        shutil.copytree(case_dir / task["inputs"], workspace, dirs_exist_ok=True)
    for relative, expected_sha in task.get("inputs_sha256", {}).items():
        path = workspace / relative
        if not path.is_file():
            raise RuntimeError(f"e2e input missing after copy: {relative}")
        actual = sha256_input(path)
        if actual != expected_sha:
            raise RuntimeError(f"e2e input sha256 mismatch: {relative}: {actual} != {expected_sha}")


def changed_preexisting(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = []
    for path, digest in before.items():
        if path not in after:
            changed.append(f"deleted:{path}")
        elif after[path] != digest:
            changed.append(f"modified:{path}")
    return changed


def evaluate(task: dict, workspace: Path, result: dict, before: dict[str, str], after: dict[str, str], case_dir: Path) -> dict:
    kind = task.get("kind", "redis_callchain")
    if kind == "redis_callchain":
        return evaluate_redis(task, workspace, result, before, after)
    failures = []
    text, tools, usage = collect_events(result["events"])
    if result["returncode"] != 0:
        failures.append(f"OPENCODE_EXIT: {result['returncode']} {result['stderr'][-500:]}")
    changed = changed_preexisting(before, after)
    if changed:
        failures.append("INPUT_MODIFIED: " + ", ".join(changed[:20]))
    checks = task.get("checks") or {}
    required_tools = checks.get("required_tools_any") or []
    if required_tools and not any(tool in tools for tool in required_tools):
        failures.append("MISSING_TOOL: " + ",".join(required_tools))
    forbidden = checks.get("forbidden_tools") or []
    used_forbidden = [tool for tool in tools if tool in forbidden]
    if used_forbidden:
        failures.append("FORBIDDEN_TOOL: " + ",".join(used_forbidden))
    expected_path = case_dir / "expected.json"
    if not expected_path.is_file():
        raise RuntimeError(f"e2e expected file not found: {expected_path}")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    graders = {
        "sales_analysis": e2e_graders.evaluate_sales,
        "reconciliation": e2e_graders.evaluate_reconciliation,
        "contract_review": e2e_graders.evaluate_contract,
    }
    if kind not in graders:
        raise RuntimeError(f"unknown e2e task kind: {kind}")
    graded = graders[kind](task, workspace, expected, failures)
    graded.update({
        "wall_ms": result["wall_ms"],
        "steps": int(usage.get("steps") or 0),
        "tools": sorted(set(tools)),
        "usage": usage,
        "final_text": text,
        "stderr": result["stderr"][-2000:],
    })
    return graded


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--case", default="redis_get_callchain")
    parser.add_argument("--output", default=None)
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--backend", choices=("cpu", "gpu", "auto"), default="cpu")
    parser.add_argument("--gpu-index", type=int, default=None)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--task-timeout", type=int, default=None)
    args = parser.parse_args()

    task, case_dir = load_task(args.case)
    package = Path(args.package).resolve()
    info = web_smoke.read_package(package, args.runtime_dir)
    kind = task.get("kind", "redis_callchain")
    if kind in OFFICE_KINDS:
        office_home = info["runtime_root"] / "runtime" / "office-python" / "python"
        if not (office_home / "bin" / "python3").is_file() and not (office_home / "python.exe").is_file():
            raise RuntimeError(f"package does not contain the bundled Office Python runtime: {office_home}")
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

    timeout = args.task_timeout if args.task_timeout is not None else int(task["timeout"])
    results = []
    for run_index in range(args.runs):
        print(f"== {task['name']} run {run_index + 1}/{args.runs}", flush=True)
        with tempfile.TemporaryDirectory(prefix="myai-e2e-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            workspace = (root / "workspace").resolve()
            workspace.mkdir()
            prepare_workspace(case_dir, task, workspace)
            port = bench.free_port()
            llama_process = None
            sampler = None
            run_result = {
                "run": run_index + 1,
                "case": task["name"],
                "ok": False,
                "strict_pass": False,
                "score": 0.0,
                "failures": [],
                "checks": {},
                "wall_ms": 0,
                "steps": 0,
                "tools": [],
                "usage": {},
                "claimed_steps": 0,
                "ordered_match": "0/0",
                "required_match": "0/0",
                "final_text": "",
                "stderr": "",
            }
            try:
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
                )
                write_workspace_config(root, workspace, port, context, task.get("permission"))
                env = agent_bench.opencode_environment(root, info["runtime_root"])
                before = snapshot_workspace(workspace)
                result = run_opencode(opencode, workspace, env, task["prompt"], timeout)
                after = snapshot_workspace(workspace)
                run_result = evaluate(task, workspace, result, before, after, case_dir)
                run_result["run"] = run_index + 1
                run_result["case"] = task["name"]
                run_result.setdefault("score", 0.0)
                run_result.setdefault("strict_pass", run_result.get("ok", False))
                run_result.setdefault("checks", {})
            except subprocess.TimeoutExpired:
                run_result["failures"] = ["TIMEOUT"]
            except Exception as exc:
                run_result["failures"] = [f"OPENCODE_ERROR: {exc}"]
            finally:
                if llama_process is not None:
                    web_smoke.stop_process(llama_process, sampler)
        results.append(run_result)
        summary = f"score={run_result.get('score', 0)} " if kind in OFFICE_KINDS else ""
        print(f"{'ok' if run_result['ok'] else 'fail'} {summary}: {', '.join(run_result['failures']) or 'passed'}", flush=True)

    passed = sum(1 for result in results if result["ok"])
    report = {
        "schema": 1,
        "case": task["name"],
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runs": args.runs,
        "passed": passed,
        "results": results,
    }
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
    return 0 if passed == args.runs else 1


if __name__ == "__main__":
    raise SystemExit(main())
