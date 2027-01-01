#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench

SMOKE_CODE = r"""
import csv
import io
import importlib.metadata
import json
import sqlite3
from pathlib import Path

import docx
import lxml
import matplotlib
import numpy
import openpyxl
import pandas
import pypdf
import pptx
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt

root = Path(".")
assert importlib.metadata.version("openpyxl") == "3.1.5"
assert importlib.metadata.version("python-docx") == "1.2.0"
assert lxml.__version__ == "6.2.1"
assert pandas.__version__ == "3.1.2"
assert numpy.__version__ == "2.6.0"
assert matplotlib.__version__ == "3.11.2"
assert importlib.metadata.version("Pillow") == "13.0.0"
assert pypdf.__version__ == "7.4.2"
assert importlib.metadata.version("python-pptx") == "1.0.2"

workbook = openpyxl.Workbook()
sheet = workbook.active
sheet.title = "销售"
sheet.append(["商品", "数量", "金额"])
sheet.append(["台灯", 2, 30.5])
sheet.append(["桌面", 3, 69.5])
workbook.save(root / "sample.xlsx")
workbook.close()

check = openpyxl.load_workbook(root / "sample.xlsx", read_only=True, data_only=True)
rows = list(check["销售"].iter_rows(values_only=True))
check.close()
assert rows[0] == ("商品", "数量", "金额")
assert sum(row[2] for row in rows[1:]) == 100
assert sum(row[1] for row in rows[1:]) == 5

document = docx.Document()
document.add_heading("采购合同", level=1)
document.add_paragraph("付款期限为 30 天。")
table = document.add_table(rows=1, cols=2)
table.rows[0].cells[0].text = "供应商"
table.rows[0].cells[1].text = "预付款比例"
row = table.add_row().cells
row[0].text = "供应商甲"
row[1].text = "20%"
document.save(root / "sample.docx")

check_document = docx.Document(root / "sample.docx")
assert check_document.paragraphs[1].text == "付款期限为 30 天。"
assert check_document.tables[0].cell(1, 1).text == "20%"

with (root / "sample.csv").open("w", encoding="utf-8", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["部门", "金额"])
    writer.writerow(["运营", "1200"])
buffer = io.StringIO()
with (root / "sample.csv").open(encoding="utf-8", newline="") as handle:
    writer = csv.writer(buffer)
    writer.writerows(row for row in csv.reader(handle) if row[0] == "运营")
assert buffer.getvalue().strip() == "运营,1200"

connection = sqlite3.connect(":memory:")
connection.execute("create table sales(amount integer)")
connection.executemany("insert into sales values (?)", [(10,), (20,), (30,)])
total = connection.execute("select sum(amount) from sales").fetchone()[0]
connection.close()
assert total == 60

data = pandas.DataFrame({"amount": [30.5, 69.5, 10.0], "qty": [2, 3, 1]})
assert float(data["amount"].sum()) == 110.0
assert int(data["qty"].sum()) == 6
assert int(numpy.array([10, 20, 30]).sum()) == 60

figure, axis = plt.subplots(figsize=(2, 1))
axis.plot([0, 1], [0, 1])
figure.savefig(root / "sample.png", dpi=60)
plt.close(figure)
image = Image.open(root / "sample.png")
assert image.size == (120, 60)
image.resize((20, 20)).save(root / "resized.png")
assert Image.open(root / "resized.png").size == (20, 20)

writer = pypdf.PdfWriter()
writer.add_blank_page(width=72, height=72)
with (root / "sample.pdf").open("wb") as handle:
    writer.write(handle)
assert len(pypdf.PdfReader(root / "sample.pdf").pages) == 1

presentation = pptx.Presentation()
slide = presentation.slides.add_slide(presentation.slide_layouts[1])
slide.shapes.title.text = "销售分析"
slide.placeholders[1].text = "净销售额 100"
presentation.save(root / "sample.pptx")
check_presentation = pptx.Presentation(root / "sample.pptx")
assert check_presentation.slides[0].shapes.title.text == "销售分析"
assert "100" in check_presentation.slides[0].placeholders[1].text

print(json.dumps({
    "python": ".".join(str(part) for part in __import__("sys").version_info[:3]),
    "openpyxl": importlib.metadata.version("openpyxl"),
    "python-docx": importlib.metadata.version("python-docx"),
    "lxml": lxml.__version__,
    "pandas": pandas.__version__,
    "numpy": numpy.__version__,
    "matplotlib": matplotlib.__version__,
    "Pillow": importlib.metadata.version("Pillow"),
    "pypdf": pypdf.__version__,
    "python-pptx": importlib.metadata.version("python-pptx"),
    "xlsx_total": 100,
    "docx_table": "20%",
    "sqlite_total": 60,
    "pandas_total": 110,
    "numpy_total": 60,
    "png_size": "20x20",
    "pdf_pages": 1,
    "pptx_title": "销售分析",
}, ensure_ascii=False))
"""


def office_python(runtime_root: Path) -> Path:
    python_home = runtime_root / "runtime" / "office-python" / "python"
    candidates = [python_home / "bin" / "python3", python_home / "python.exe"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError(f"bundled Office Python not found under {python_home}")


def run_smoke(package: Path, runtime_dir: str | None, output: str | None) -> dict:
    env_map = bench.read_env(package / "runtime.env")
    runtime_root = bench.locate_runtime(package, env_map, runtime_dir)
    python = office_python(runtime_root)
    guide = runtime_root / "runtime" / "office-python" / "AGENTS.md"
    if not guide.is_file():
        raise RuntimeError(f"bundled Office guide not found: {guide}")
    with tempfile.TemporaryDirectory(prefix="myai-office-smoke-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        home = root / "home"
        workspace.mkdir()
        home.mkdir()
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV"):
            env.pop(key, None)
        env.update({
            "HOME": str(home),
            "USERPROFILE": str(home),
            "PATH": str(python.parent) + os.pathsep + env.get("PATH", ""),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONNOUSERSITE": "1",
        })
        result = subprocess.run(
            [str(python), "-c", SMOKE_CODE],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"bundled Office Python smoke failed:\n{result.stdout}\n{result.stderr}")
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    report = {"ok": True, "runtime_root": str(runtime_root), **payload}
    if output:
        Path(output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    try:
        report = run_smoke(Path(args.package).resolve(), args.runtime_dir, args.output)
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
