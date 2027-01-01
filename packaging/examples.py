#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "e2e"
CASES = [
    ("01-Redis源码分析", "redis_get_callchain"),
    ("02-销售数据分析", "retail_sales_analysis"),
    ("03-财务对账", "financial_reconciliation"),
    ("04-合同审阅", "contract_review"),
]
README = """# MyAI 演示数据

四个案例沿用自动测试的原始数据，任务说明采用日常问法，不包含标准答案。

使用方法：

1. 解压本数据包。
2. 打开对应案例文件夹，阅读 `任务说明.txt`。
3. 双击 MyAI，在启动窗口选择该案例下的 `工作区` 文件夹，确认运行模式后点击「启动」。
4. 将 `任务说明.txt` 中分隔线后的问题发给 MyAI。这些案例可以离线完成。
5. 点击对话中的探索记录，查看它读了哪些文件。可以追问结论的依据。

目录：

| 案例 | 工作区 | 说明 |
|---|---|---|
| 01-Redis源码分析 | `01-Redis源码分析/工作区` | 完整 Redis 7.2.5 源码 |
| 02-销售数据分析 | `02-销售数据分析/工作区` | 54 万行真实销售 Excel 和统计口径 |
| 03-财务对账 | `03-财务对账/工作区` | 约 2 万条仿真财务记录和对账规则 |
| 04-合同审阅 | `04-合同审阅/工作区` | 三份仿真合同、模板、制度和补充协议 |

数据来源和许可证见每个案例文件夹中的 `数据来源与许可.md`。
"""


def add_tree(archive: zipfile.ZipFile, source: Path, arcname: str) -> None:
    for path in sorted(source.rglob("*")):
        if path.is_file():
            archive.write(path, (Path(arcname) / path.relative_to(source)).as_posix())


def build(output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="myai-examples-", ignore_cleanup_errors=True) as temporary:
        staging = Path(temporary) / "MyAI-Examples"
        staging.mkdir()
        (staging / "README.md").write_text(README, encoding="utf-8")
        for folder_name, case in CASES:
            case_dir = FIXTURES / case
            task = json.loads((case_dir / "task.json").read_text(encoding="utf-8"))
            target = staging / folder_name
            workspace = target / "工作区"
            workspace.mkdir(parents=True)
            prompt = (case_dir / "demo.txt").read_text(encoding="utf-8").strip()
            (target / "任务说明.txt").write_text(
                "【使用方法】在 MyAI 中选择与本文件同级的“工作区”文件夹作为工作区，然后从分隔线后复制任务内容发送给 MyAI。\n"
                "============================================================\n"
                + prompt + "\n",
                encoding="utf-8",
            )
            upstream = case_dir / "UPSTREAM.md"
            if upstream.is_file():
                shutil.copyfile(upstream, target / "数据来源与许可.md")
            archive_name = task.get("archive")
            if archive_name:
                archive_path = case_dir / archive_name
                with tarfile.open(archive_path, "r:gz") as package:
                    members = []
                    for member in package.getmembers():
                        parts = Path(member.name).parts
                        if len(parts) <= 1:
                            continue
                        member.name = str(Path(*parts[1:]))
                        members.append(member)
                    if sys.version_info >= (3, 12):
                        package.extractall(workspace, members=members, filter="data")
                    else:
                        package.extractall(workspace, members=members)
            inputs = task.get("inputs")
            if inputs:
                add_tree_source = case_dir / inputs
                shutil.copytree(add_tree_source, workspace, dirs_exist_ok=True)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            add_tree(archive, staging, "MyAI-Examples")
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT / "dist" / "MyAI-Examples.zip"))
    args = parser.parse_args()
    output = build(Path(args.output).resolve())
    size_mb = output.stat().st_size / 1_000_000
    print(f"Examples archive: {output} ({size_mb:.2f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
