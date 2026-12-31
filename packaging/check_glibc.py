#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

GLIBC_VERSION = re.compile(r"GLIBC_(\d+)\.(\d+)")


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def elf_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        candidates = sorted(path.rglob("*")) if path.is_dir() else [path]
        for candidate in candidates:
            if not candidate.is_file():
                continue
            try:
                with candidate.open("rb") as stream:
                    if stream.read(4) != b"\x7fELF":
                        continue
            except OSError:
                continue
            files.append(candidate)
    return files


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--max-version", default="2.35")
    args = parser.parse_args()

    readelf = shutil.which("readelf")
    if not readelf:
        print("readelf is required", file=sys.stderr)
        return 2

    files = elf_files(args.paths)
    if not files:
        print("No ELF files found", file=sys.stderr)
        return 2

    versions: set[str] = set()
    for path in files:
        result = subprocess.run(
            [readelf, "--version-info", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            print(f"readelf failed: {path}: {result.stderr.strip()}", file=sys.stderr)
            return 2
        versions.update(f"{major}.{minor}" for major, minor in GLIBC_VERSION.findall(result.stdout))

    if not versions:
        print("No GLIBC version requirements found", file=sys.stderr)
        return 2

    maximum = max(versions, key=version_key)
    print(f"GLIBC required: max={maximum} files={len(files)} limit={args.max_version}", flush=True)
    if version_key(maximum) > version_key(args.max_version):
        print(f"GLIBC requirement {maximum} exceeds limit {args.max_version}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
