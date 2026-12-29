#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

START = "<!-- local-benchmark:start -->"
END = "<!-- local-benchmark:end -->"


def fmt_ms(value) -> str:
    if not isinstance(value, (int, float)):
        return "-"
    value = float(value)
    if value >= 1000:
        return f"{value / 1000:.1f}s"
    return f"{value:.0f}ms"


def fmt_tps(value) -> str:
    if not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.1f} tok/s"


def fmt_gb(value) -> str:
    if not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.2f} GB"


def config_label(data: dict) -> str:
    backend = data.get("backend") or "cpu"
    threads = data.get("threads")
    gpu = data.get("gpu_model")
    if backend == "gpu" and gpu:
        base = str(gpu)
    elif backend == "cpu":
        base = "CPU"
    else:
        base = str(backend)
    if threads is not None:
        base += f" · {threads} 线程"
    return base


def file_link(path: Path, label: str, base_dir: Path) -> str:
    try:
        relative = path.resolve().relative_to(base_dir.resolve())
    except ValueError:
        relative = Path(path.name)
    return f"[{label}]({relative.as_posix()})"


def render_direct_rows(items: list[tuple[Path, dict]], base_dir: Path) -> list[str]:
    rows = []
    for path, data in items:
        run_count = len(data.get("runs") or [])
        label = config_label(data)
        if run_count > 1:
            label += f" · {run_count} 次中位数"
        rows.append(
            f"| {file_link(path, label, base_dir)} | {data.get('backend', '-')} | "
            f"{fmt_ms(data.get('server_ready_ms'))} | {fmt_ms(data.get('ttft_ms'))} | "
            f"{fmt_tps(data.get('predicted_per_second'))} | {fmt_gb(data.get('ram_peak_gb'))} | "
            f"{fmt_gb(data.get('vram_peak_gb'))} |"
        )
    return rows


def task_cell(data: dict, name: str) -> str:
    for task in data.get("tasks") or []:
        if task.get("name") != name:
            continue
        wall = fmt_ms(task.get("wall_ms"))
        summary = ""
        if task.get("runs"):
            summary = f" ({task.get('correct', 0)}/{task.get('runs')})"
        return wall + summary
    return "-"


def render_agent_rows(items: list[tuple[Path, dict]], base_dir: Path) -> list[str]:
    rows = []
    for path, data in items:
        run_count = len(data.get("runs") or [])
        label = config_label(data)
        if run_count > 1:
            label += f" · {run_count} 次"
        rows.append(
            f"| {file_link(path, label, base_dir)} | {data.get('backend', '-')} | "
            f"{task_cell(data, 'read')} | {task_cell(data, 'grep')} | "
            f"{task_cell(data, 'callchain')} | {fmt_gb(data.get('ram_peak_gb'))} | "
            f"{fmt_gb(data.get('vram_peak_gb'))} |"
        )
    return rows


def render_block(input_dir: Path, base_dir: Path) -> str:
    direct: list[tuple[Path, dict]] = []
    agent: list[tuple[Path, dict]] = []
    if input_dir.is_dir():
        for path in sorted(input_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            if "tasks" in data and "runs" in data:
                agent.append((path, data))
            elif "ttft_ms" in data and "backend" in data:
                direct.append((path, data))
    lines = ["> 本区块由 `tests/render_local_benchmark.py` 从 `benchmarks/local/*.json` 自动生成。"]
    if not direct and not agent:
        lines.append("> 尚无本机实测 JSON；运行脚本并放入 `benchmarks/local/` 后会自动更新。")
        return "\n".join(lines)
    if direct:
        lines.extend([
            "",
            "**直接推理**",
            "",
            "| 配置 | 后端 | 启动就绪 | 首字延迟 | 生成速度 | 峰值内存 | 峰值显存 |",
            "|---|---|---:|---:|---:|---:|---:|",
            *render_direct_rows(direct, base_dir),
        ])
    if agent:
        lines.extend([
            "",
            "**Agent 任务（括号内为正确次数/运行次数）**",
            "",
            "| 配置 | 后端 | read | grep | 调用链 | 峰值内存 | 峰值显存 |",
            "|---|---|---:|---:|---:|---:|---:|",
            *render_agent_rows(agent, base_dir),
        ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="benchmarks/local")
    parser.add_argument("--readme", default="README.md")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    readme_path = Path(args.readme)
    content = readme_path.read_text(encoding="utf-8")
    block = render_block(input_dir, readme_path.parent)
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    if not pattern.search(content):
        raise SystemExit(f"README markers not found: {START} / {END}")
    updated = pattern.sub(lambda _: f"{START}\n{block}\n{END}", content, count=1)
    if args.check:
        if updated != content:
            print("README local benchmark section is out of date")
            return 1
        print("README local benchmark section is up to date")
        return 0
    if updated != content:
        readme_path.write_text(updated, encoding="utf-8")
        print("Updated README local benchmark section")
    else:
        print("README local benchmark section is already up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
