#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from download import download
from verify import sha256, verify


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
    names = {name, name + ".exe"}
    matches = [path for path in root.rglob("*") if path.is_file() and path.name in names]
    if not matches:
        raise RuntimeError(f"Binary not found: {name}")
    return matches[0]


def fetch(info: dict, cache_dir: Path) -> Path:
    path = cache_dir / info["filename"]
    if not path.is_file():
        download(info["url"], path)
    verify(path, info["sha256"])
    return path


def package_name(target: str) -> str:
    names = {
        "ubuntu-x64": "MyAI-Linux-x64",
        "ubuntu-x64-cuda-12.8": "MyAI-Linux-x64-CUDA12.8",
        "macos-arm64": "MyAI-macOS-arm64",
        "windows-x64-cpu": "MyAI-Windows-x64",
        "windows-x64-cuda-12.4": "MyAI-Windows-x64-CUDA12.4",
    }
    return names[target]


def launcher_files(repo: Path, target: str) -> list[tuple[Path, Path]]:
    if target.startswith("ubuntu"):
        return [(repo / "launcher/linux/MyAI.sh", Path("MyAI.sh"))]
    if target.startswith("macos"):
        return [(repo / "launcher/macos/MyAI.command", Path("MyAI.command"))]
    return [
        (repo / "launcher/windows/MyAI.bat", Path("MyAI.bat")),
        (repo / "launcher/windows/MyAI.ps1", Path("MyAI.ps1")),
    ]


def opencode_target(target: str) -> str:
    if target.startswith("ubuntu"):
        return "ubuntu-x64"
    if target.startswith("macos"):
        return "macos-arm64"
    return "windows-x64-cpu"


def write_runtime_env(path: Path, manifest: dict, target: str, model_name: str, model: dict) -> None:
    values = {
        "MYAI_TARGET": target,
        "MYAI_MODEL_NAME": model_name,
        "MYAI_MODEL_FILENAME": model["filename"],
        "MYAI_MODEL_ALIAS": "myai-ornith-9b-q4",
        "MYAI_MIN_DRAM_GB": model["min_dram_gb"],
        "MYAI_MIN_VRAM_GB": model["min_vram_gb"],
        "MYAI_LLAMA_VERSION": manifest["llama_cpp"]["version"],
        "MYAI_OPENCODE_VERSION": manifest["opencode"]["version"],
        "MYAI_KV_CACHE_TYPE": model.get("kv_cache_type", "q8_0"),
    }
    if model.get("spec_type"):
        values["MYAI_SPEC_TYPE"] = model["spec_type"]
        values["MYAI_SPEC_DRAFT_N_MAX"] = model.get("spec_draft_n_max", 3)
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")


def write_checksums(package_root: Path) -> None:
    lines = []
    for path in sorted(package_root.rglob("*")):
        if not path.is_file() or path.name == "SHA256SUMS":
            continue
        lines.append(f"{sha256(path)}  {path.relative_to(package_root).as_posix()}")
    (package_root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_zip(package_root: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for path in sorted(package_root.rglob("*")):
            if path.is_file():
                archive.write(path, f"{package_root.name}/{path.relative_to(package_root).as_posix()}")


def build(args: argparse.Namespace) -> Path:
    repo = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo / "packaging/manifest.json").read_text(encoding="utf-8"))
    target = args.target
    if target not in manifest["llama_cpp"]["artifacts"]:
        raise ValueError(f"Unknown target: {target}")
    model_name = args.model
    if model_name not in manifest["models"]:
        raise ValueError(f"Unknown model: {model_name}")
    model = manifest["models"][model_name]
    cache_dir = Path(args.cache_dir).resolve()
    dist_dir = Path(args.dist_dir).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)

    name = package_name(target)
    package_root = dist_dir / name
    if package_root.exists():
        shutil.rmtree(package_root)
    (package_root / "runtime/llama").mkdir(parents=True)
    (package_root / "runtime/opencode").mkdir(parents=True)
    (package_root / "models").mkdir(parents=True)
    (package_root / "config").mkdir(parents=True)
    (package_root / "workspace").mkdir(parents=True)

    llama_info = manifest["llama_cpp"]["artifacts"][target]
    llama_archive = fetch(llama_info, cache_dir)
    extract(llama_archive, package_root / "runtime/llama")
    if llama_info.get("cudart"):
        cudart_archive = fetch(llama_info["cudart"], cache_dir)
        extract(cudart_archive, package_root / "runtime/llama")
    llama_binary = find_binary(package_root / "runtime/llama", "llama-server")
    if os.name != "nt":
        llama_binary.chmod(llama_binary.stat().st_mode | 0o111)

    opencode_info = manifest["opencode"]["artifacts"][opencode_target(target)]
    opencode_archive = fetch(opencode_info, cache_dir)
    extract(opencode_archive, package_root / "runtime/opencode")
    opencode_binary = find_binary(package_root / "runtime/opencode", "opencode")
    if os.name != "nt":
        opencode_binary.chmod(opencode_binary.stat().st_mode | 0o111)

    model_path = cache_dir / model["filename"]
    if not model_path.is_file():
        download(f"https://huggingface.co/{model['repository']}/resolve/{model['revision']}/{model['filename']}", model_path)
    verify(model_path, model["sha256"])
    shutil.copyfile(model_path, package_root / "models" / model["filename"])

    for source, relative in launcher_files(repo, target):
        destination = package_root / relative
        shutil.copyfile(source, destination)
        if os.name != "nt":
            destination.chmod(destination.stat().st_mode | 0o111)

    shutil.copyfile(repo / "packaging/manifest.json", package_root / "manifest.json")
    write_runtime_env(package_root / "config/runtime.env", manifest, target, model_name, model)
    write_checksums(package_root)
    print(f"Package directory: {package_root}")
    if not args.no_zip:
        zip_path = dist_dir / f"{name}.zip"
        if zip_path.exists():
            zip_path.unlink()
        make_zip(package_root, zip_path)
        print(f"Package archive: {zip_path}")
    return package_root


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo / "packaging/manifest.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=manifest["llama_cpp"]["artifacts"])
    parser.add_argument("--model", default=next(iter(manifest["models"])))
    parser.add_argument("--cache-dir", default=str(repo / "packaging/cache"))
    parser.add_argument("--dist-dir", default=str(repo / "dist"))
    parser.add_argument("--no-zip", action="store_true")
    build(parser.parse_args())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
