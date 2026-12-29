#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import time
from pathlib import Path

ORDER = {
    "MyAI-Linux-x64": 0,
    "MyAI-Windows-x64": 1,
    "MyAI-Linux-x64-DFlash": 2,
    "MyAI-Windows-x64-DFlash": 3,
}


def fmt_ms(value) -> str:
    if value is None:
        return "n/a"
    value = float(value)
    if value >= 1000:
        return f"{value / 1000:.1f}s"
    return f"{value:.0f}ms"


def fmt_tps(value) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):.1f} tok/s"


def fmt_duration(value) -> str:
    if value is None:
        return "n/a"
    value = float(value)
    if value >= 60000:
        return f"{int(value // 60000)}m {int((value % 60000) / 1000):02d}s"
    if value >= 1000:
        return f"{value / 1000:.1f}s"
    return f"{value:.0f}ms"


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def build_svg(results: list[dict], commit: str, run_url: str, generated_at: str) -> str:
    width = 1040
    top = 92
    row_h = 58
    height = top + row_h * max(len(results), 1) + 72
    cols = [28, 360, 520, 665, 820, 980]
    headers = ["测试包", "模型加载", "首字延迟", "生成速度", "Read 任务", "Grep 任务"]
    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="MyAI CPU benchmark">',
        '<rect width="100%" height="100%" rx="14" fill="#ffffff" stroke="#e5e7eb"/>',
        '<text x="28" y="38" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="22" font-weight="700" fill="#111827">MyAI · CPU 实测</text>',
        '<text x="28" y="64" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="13" fill="#6b7280">GitHub Actions · 真实 9B 模型 + OpenCode Agent · 无 GPU · 2 线程</text>',
    ]
    for x, label in zip(cols, headers):
        anchor = "start" if label == "测试包" else "end"
        lines.append(f'<text x="{x}" y="{top - 14}" text-anchor="{anchor}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="12" font-weight="600" fill="#6b7280">{esc(label)}</text>')
    for idx, item in enumerate(results):
        y = top + idx * row_h
        if idx % 2 == 0:
            lines.append(f'<rect x="16" y="{y - 18}" width="{width - 32}" height="{row_h - 4}" rx="8" fill="#f8fafc"/>')
        name = item.get("package", "unknown")
        os_name = "Windows" if "Windows" in name else "Linux" if "Linux" in name else item.get("os", "")
        variant = item.get("variant", "")
        sub = f'{os_name} · {item.get("threads", "?")} CPU threads' + (f' · {variant}' if variant else "")
        baseline = y + 12
        lines.append(f'<text x="{cols[0]}" y="{baseline}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="14" font-weight="600" fill="#111827">{esc(name)}</text>')
        lines.append(f'<text x="{cols[0]}" y="{baseline + 18}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="11" fill="#6b7280">{esc(sub)}</text>')
        agent = item.get("agent") or {}
        values = [
            fmt_ms(item.get("server_ready_ms")),
            fmt_ms(item.get("ttft_ms")),
            fmt_tps(item.get("predicted_per_second")),
            fmt_duration(agent.get("read_ms")),
            fmt_duration(agent.get("grep_ms")),
        ]
        for x, value in zip(cols[1:], values):
            lines.append(f'<text x="{x}" y="{baseline}" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="13" fill="#111827">{esc(value)}</text>')
    footer_y = top + row_h * max(len(results), 1) + 22
    commit_text = esc(commit[:7]) if commit else "unknown"
    if run_url:
        commit_text = f'<a href="{esc(run_url)}">{commit_text}</a>'
    lines.append(f'<text x="28" y="{footer_y}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="11" fill="#6b7280">更新: {esc(generated_at)} · commit {commit_text} · CI 虚拟机性能存在波动，仅供硬件选型参考</text>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results_dir")
    parser.add_argument("--output-dir", default="benchmark-out")
    parser.add_argument("--commit", default="")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args()

    results: list[dict] = []
    for path in Path(args.results_dir).rglob("benchmark.json"):
        results.append(json.loads(path.read_text(encoding="utf-8")))
    results.sort(key=lambda item: (ORDER.get(item.get("package", ""), 99), item.get("package", "")))
    if not results:
        raise SystemExit("No benchmark.json files found")
    generated_at = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    report = {
        "schema": 1,
        "generated_at": generated_at,
        "commit": args.commit,
        "run_url": args.run_url,
        "results": results,
    }
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "latest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output_dir / "history.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output_dir / "latest.svg").write_text(build_svg(results, args.commit, args.run_url, generated_at), encoding="utf-8")
    print(f"Wrote {len(results)} benchmark results to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
