#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from download import download
from myai_context import read_model_context
from verify import sha256, verify

MAX_ASSET_BYTES = 2 * 1024 * 1024 * 1024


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
    for attempt in range(2):
        if not path.is_file():
            download(info["url"], path)
        try:
            verify(path, info["sha256"])
            return path
        except RuntimeError:
            path.unlink(missing_ok=True)
            if attempt == 1:
                raise
    raise RuntimeError(f"Unable to fetch verified artifact: {info['filename']}")


def load_opentui_parsers(repo: Path, manifest: dict) -> dict:
    path = repo / "packaging/opentui-parsers.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("opencode_version") != manifest["opencode"]["version"]:
        raise RuntimeError("OpenTUI parser manifest does not match OpenCode version")
    if not data.get("languages"):
        raise RuntimeError("No OpenTUI parser languages configured")
    return data


def install_opentui_parsers(runtime_dir: Path, cache_dir: Path, parser_manifest: dict) -> tuple[int, int]:
    parser_cache = cache_dir / "opentui-tree-sitter"
    root = runtime_dir / "opentui" / "tree-sitter"
    languages_dir = root / "languages"
    queries_dir = root / "queries"
    languages_dir.mkdir(parents=True, exist_ok=True)
    queries_dir.mkdir(parents=True, exist_ok=True)
    language_count = 0
    query_count = 0
    for entry in parser_manifest["languages"].values():
        wasm = entry["wasm"]
        shutil.copyfile(fetch(wasm, parser_cache), languages_dir / wasm["filename"])
        language_count += 1
        for query in entry.get("queries", []):
            shutil.copyfile(fetch(query, parser_cache), queries_dir / query["filename"])
            query_count += 1
    return language_count, query_count


def load_office_python(repo: Path, platform: str) -> dict:
    path = repo / "packaging/office-python.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if platform not in data.get("artifacts", {}):
        raise RuntimeError(f"Office Python runtime is not configured for {platform}")
    if platform not in data.get("wheels", {}):
        raise RuntimeError(f"Office Python wheels are not configured for {platform}")
    return data


def install_office_python(
    runtime_dir: Path,
    cache_dir: Path,
    office_manifest: dict,
    platform: str,
    guide: Path,
) -> int:
    info = office_manifest["artifacts"][platform]
    office_root = runtime_dir / "office-python"
    with tarfile.open(fetch(info, cache_dir), "r:gz") as package:
        members = []
        for member in package.getmembers():
            stripped = member.name.lstrip("./")
            if stripped == "python/share/terminfo" or stripped.startswith("python/share/terminfo/"):
                continue
            members.append(member)
        if sys.version_info >= (3, 12):
            package.extractall(office_root, members=members, filter="data")
        else:
            package.extractall(office_root, members=members)
    python_home = office_root / "python"
    site_packages = python_home / info["site_packages"]
    site_packages.mkdir(parents=True, exist_ok=True)
    wheels = office_manifest["wheels"][platform]
    for wheel in wheels:
        wheel_path = fetch(wheel, cache_dir)
        with zipfile.ZipFile(wheel_path) as package:
            for member in package.infolist():
                name = Path(member.filename)
                if name.is_absolute() or ".." in name.parts:
                    raise RuntimeError(f"Unsafe wheel entry: {member.filename}")
            package.extractall(site_packages)
    if os.name != "nt":
        for name in ("python3", "python3.12", "python"):
            binary = python_home / "bin" / name
            if binary.exists():
                binary.chmod(binary.stat().st_mode | 0o111)
    if not guide.is_file():
        raise RuntimeError(f"Office guide not found: {guide}")
    shutil.copyfile(guide, office_root / "AGENTS.md")
    return len(wheels)


def resolve_platform(target: str, manifest: dict) -> str:
    platforms = manifest["llama_cpp"].get("platforms", {})
    if target in platforms:
        return target
    for name, backends in platforms.items():
        if target in backends.values():
            return name
    return target


def package_name(platform: str, model_name: str) -> str:
    names = {
        "ubuntu-x64": "MyAI-Linux-x64",
        "macos-arm64": "MyAI-macOS-arm64",
        "windows-x64-cpu": "MyAI-Windows-x64",
    }
    name = names[platform]
    if model_name.endswith("-dflash"):
        name += "-DFlash"
    return name


def launcher_files(repo: Path, target: str) -> list[tuple[Path, Path]]:
    if target.startswith("ubuntu"):
        return [(repo / "launcher/linux" / name, Path(name)) for name in ("MyAI.sh", "MyAI.desktop", "MyAI-check-env.sh", "MyAI-check-env.desktop", "MyAI-set-workspace.sh", "MyAI-set-workspace.desktop")] + [(repo / "launcher/myai_context.py", Path("myai_context.py"))]
    if target.startswith("macos"):
        return [(repo / "launcher/macos/MyAI.command", Path("MyAI.command")), (repo / "launcher/myai_context.py", Path("myai_context.py"))]
    return [
        (repo / "launcher/windows/MyAI.bat", Path("MyAI.bat")),
        (repo / "launcher/windows/MyAI.ps1", Path("MyAI.ps1")),
        (repo / "launcher/myai_web_check.py", Path("myai_web_check.py")),
        (repo / "launcher/windows/MyAI-check-env.bat", Path("MyAI-check-env.bat")),
        (repo / "launcher/windows/MyAI-check-env.ps1", Path("MyAI-check-env.ps1")),
        (repo / "launcher/windows/MyAI-set-workspace.bat", Path("MyAI-set-workspace.bat")),
        (repo / "launcher/myai_context.py", Path("myai_context.py")),
    ]


def opencode_target(target: str) -> str:
    if target.startswith("ubuntu"):
        return "ubuntu-x64"
    if target.startswith("macos"):
        return "macos-arm64"
    return "windows-x64-cpu"


def ripgrep_target(target: str) -> str:
    return opencode_target(target)


def split_model(model_path: Path, output_prefix: Path, split_bin: Path, max_size: str) -> list[Path]:
    print(f"Splitting model into shards (max {max_size})", flush=True)
    result = subprocess.run(
        [str(split_bin), "--split", "--split-max-size", max_size, str(model_path), str(output_prefix)],
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"llama-gguf-split failed with exit code {result.returncode}")
    shards = sorted(output_prefix.parent.glob(output_prefix.name + "-*-of-*.gguf"))
    if not shards:
        single = output_prefix.with_suffix(".gguf")
        if single.is_file():
            shards = [single]
        else:
            raise RuntimeError("No model shards produced")
    for shard in shards:
        if shard.stat().st_size >= MAX_ASSET_BYTES:
            raise RuntimeError(f"Model shard exceeds GitHub asset limit: {shard.name}")
    return shards


def make_runtime_archive(runtime_dir: Path, archive_path: Path) -> None:
    with tarfile.open(archive_path, "w:gz", compresslevel=6, format=tarfile.PAX_FORMAT) as archive:
        archive.add(runtime_dir, arcname="runtime")


def write_runtime_env(
    path: Path,
    manifest: dict,
    target: str,
    model_name: str,
    model: dict,
    shards: list[str],
    runtime: dict,
    model_context: int,
) -> None:
    values = {
        "MYAI_TARGET": target,
        "MYAI_MODEL_NAME": model_name,
        "MYAI_MODEL_FILENAME": shards[0],
        "MYAI_MODEL_SHARDS": ",".join(shards),
        "MYAI_MODEL_SHARD_COUNT": len(shards),
        "MYAI_MODEL_ALIAS": "myai-ornith-9b-q4",
        "MYAI_MODEL_CONTEXT": model_context,
        "MYAI_MIN_DRAM_GB": model["min_dram_gb"],
        "MYAI_CPU_MIN_DRAM_GB": model.get("cpu_min_dram_gb", model["min_dram_gb"]),
        "MYAI_MIN_VRAM_GB": model["min_vram_gb"],
        "MYAI_LLAMA_VERSION": manifest["llama_cpp"]["version"],
        "MYAI_OPENCODE_VERSION": manifest["opencode"]["version"],
        "MYAI_RIPGREP_VERSION": manifest["ripgrep"]["version"],
        "MYAI_OFFICE_PYTHON_VERSION": runtime["office_python"]["version"],
        "MYAI_RUNTIME_ARCHIVE": runtime["archive"],
        "MYAI_RUNTIME_SHA256": runtime["sha256"],
        "MYAI_RUNTIME_ID": runtime["id"],
        "MYAI_KV_CACHE_TYPE": model.get("kv_cache_type", "q8_0"),
    }
    if model.get("spec_type"):
        values["MYAI_SPEC_TYPE"] = model["spec_type"]
        values["MYAI_SPEC_DRAFT_N_MAX"] = model.get("spec_draft_n_max", 3)
    if model.get("draft"):
        values["MYAI_SPEC_DRAFT_MODEL"] = model["draft"]["filename"]
    variant = manifest["models"].get("ornith-9b-q4-dflash")
    if variant and model["sha256"] == variant["sha256"]:
        values["MYAI_DFLASH_FILE"] = variant["draft"]["filename"]
        values["MYAI_DFLASH_SHA256"] = variant["draft"]["sha256"]
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")


def write_release_manifest(path: Path, manifest: dict, target: str, name: str, model_name: str,
                           model: dict, shards: list[Path], runtime: dict, model_context: int) -> None:
    data = {
        "format": 1,
        "target": target,
        "package": name,
        "runtime": {
            "archive": runtime["archive"],
            "sha256": runtime["sha256"],
            "id": runtime["id"],
            "llama_cpp": manifest["llama_cpp"]["version"],
            "opencode": manifest["opencode"]["version"],
            "ripgrep": manifest["ripgrep"]["version"],
            "office_python": runtime["office_python"],
            "opentui_parsers": runtime["opentui_parsers"],
        },
        "model": {
            "name": model_name,
            "entry": shards[0].name,
            "shards": [
                {"filename": shard.name, "size": shard.stat().st_size, "sha256": sha256(shard)}
                for shard in shards
            ],
            "source": {
                "repository": model["repository"],
                "revision": model["revision"],
                "filename": model["filename"],
                "sha256": model["sha256"],
                "size": model["size"],
            },
            "kv_cache_type": model.get("kv_cache_type", "q8_0"),
            "context_length": model_context,
            "spec_type": model.get("spec_type"),
            "spec_draft_n_max": model.get("spec_draft_n_max"),
            "draft": model.get("draft"),
        },
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_checksums(package_root: Path) -> None:
    lines = []
    for path in sorted(package_root.rglob("*")):
        if not path.is_file() or path.name == "SHA256SUMS":
            continue
        lines.append(f"{sha256(path)}  {path.relative_to(package_root).as_posix()}")
    (package_root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build(args: argparse.Namespace) -> Path:
    repo = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo / "packaging/manifest.json").read_text(encoding="utf-8"))
    target = args.target
    if target not in manifest["llama_cpp"]["artifacts"]:
        raise ValueError(f"Unknown target: {target}")
    platform = resolve_platform(target, manifest)
    if platform not in manifest["llama_cpp"].get("platforms", {}):
        raise ValueError(f"Unknown platform: {platform}")
    model_name = args.model
    if model_name not in manifest["models"]:
        raise ValueError(f"Unknown model: {model_name}")
    model = manifest["models"][model_name]
    opentui_parsers = load_opentui_parsers(repo, manifest)
    office_manifest = load_office_python(repo, platform)
    cache_dir = Path(args.cache_dir).resolve()
    dist_dir = Path(args.dist_dir).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)

    name = package_name(platform, model_name)
    package_root = dist_dir / name
    work_root = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=str(dist_dir)))
    runtime_dir = work_root / "runtime"
    package_stage = work_root / "package"
    package_stage.mkdir(parents=True)
    try:
        (runtime_dir / "opencode").mkdir(parents=True)
        (runtime_dir / "rg").mkdir(parents=True)

        backends = manifest["llama_cpp"]["platforms"][platform]
        split_binary = None
        local_gpu_archive = args.llama_gpu_archive.resolve() if args.llama_gpu_archive else None
        local_gpu_cudart = args.llama_gpu_cudart_archive.resolve() if args.llama_gpu_cudart_archive else None
        if bool(local_gpu_archive) != bool(local_gpu_cudart):
            raise ValueError("Both --llama-gpu-archive and --llama-gpu-cudart-archive are required")
        if local_gpu_archive and "gpu" not in backends:
            raise ValueError("Local GPU archive supplied for a platform without a GPU backend")

        def prepare_llama(artifact_key: str, dirname: str) -> Path:
            info = manifest["llama_cpp"]["artifacts"][artifact_key]
            destination = runtime_dir / dirname
            destination.mkdir(parents=True, exist_ok=True)
            if local_gpu_archive and artifact_key == backends.get("gpu"):
                extract(local_gpu_archive, destination)
                extract(local_gpu_cudart, destination)
            else:
                extract(fetch(info, cache_dir), destination)
                if info.get("cudart"):
                    extract(fetch(info["cudart"], cache_dir), destination)
            server = find_binary(destination, "llama-server")
            split = find_binary(destination, "llama-gguf-split")
            if os.name != "nt":
                server.chmod(server.stat().st_mode | 0o111)
                split.chmod(split.stat().st_mode | 0o111)
            return split

        if "cpu" in backends:
            split_binary = prepare_llama(backends["cpu"], "llama-cpu")
        if "gpu" in backends:
            gpu_split = prepare_llama(backends["gpu"], "llama-cuda")
            split_binary = split_binary or gpu_split
        if "metal" in backends:
            metal_split = prepare_llama(backends["metal"], "llama-metal")
            split_binary = split_binary or metal_split
        if split_binary is None:
            raise RuntimeError("No llama.cpp backend configured")

        opencode_info = manifest["opencode"]["artifacts"][opencode_target(platform)]
        opencode_archive = fetch(opencode_info, cache_dir)
        extract(opencode_archive, runtime_dir / "opencode")
        opencode_binary = find_binary(runtime_dir / "opencode", "opencode")
        if os.name != "nt":
            opencode_binary.chmod(opencode_binary.stat().st_mode | 0o111)

        rg_info = manifest["ripgrep"]["artifacts"][ripgrep_target(platform)]
        rg_archive = fetch(rg_info, cache_dir)
        extract(rg_archive, runtime_dir / "rg")
        rg_binary = find_binary(runtime_dir / "rg", "rg")
        if os.name != "nt":
            rg_binary.chmod(rg_binary.stat().st_mode | 0o111)

        parser_languages, parser_queries = install_opentui_parsers(runtime_dir, cache_dir, opentui_parsers)
        office_packages = install_office_python(
            runtime_dir,
            cache_dir,
            office_manifest,
            platform,
            repo / "packaging/office-python/AGENTS.md",
        )

        shutil.copyfile(repo / "launcher/myai_startup.py", runtime_dir / "myai_startup.py")
        archive_name = f"{name}.runtime.tar.gz"
        make_runtime_archive(runtime_dir, package_stage / archive_name)
        runtime_sha = sha256(package_stage / archive_name)
        runtime = {
            "archive": archive_name,
            "sha256": runtime_sha,
            "id": runtime_sha[:16],
            "office_python": {
                "version": office_manifest["version"],
                "packages": office_packages,
            },
            "opentui_parsers": {
                "languages": parser_languages,
                "queries": parser_queries,
            },
        }

        model_path = cache_dir / model["filename"]
        if not model_path.is_file():
            download(f"https://huggingface.co/{model['repository']}/resolve/{model['revision']}/{model['filename']}", model_path)
        verify(model_path, model["sha256"])
        model_context = read_model_context(model_path)
        if model.get("shard_max_size"):
            output_prefix = package_stage / Path(model["filename"]).stem
            shards = split_model(model_path, output_prefix, split_binary, model["shard_max_size"])
        else:
            shard = package_stage / model["filename"]
            shutil.copyfile(model_path, shard)
            shards = [shard]

        draft = model.get("draft")
        if draft:
            draft_path = cache_dir / draft["filename"]
            if not draft_path.is_file():
                download(f"https://huggingface.co/{draft['repository']}/resolve/{draft['revision']}/{draft['filename']}", draft_path)
            verify(draft_path, draft["sha256"])
            shutil.copyfile(draft_path, package_stage / draft["filename"])

        for source, relative in launcher_files(repo, platform):
            destination = package_stage / relative
            shutil.copyfile(source, destination)
            if os.name != "nt":
                destination.chmod(destination.stat().st_mode | 0o111)

        write_runtime_env(
            package_stage / "runtime.env",
            manifest,
            platform,
            model_name,
            model,
            [shard.name for shard in shards],
            runtime,
            model_context,
        )
        write_release_manifest(
            package_stage / "manifest.json",
            manifest,
            platform,
            name,
            model_name,
            model,
            shards,
            runtime,
            model_context,
        )
        write_checksums(package_stage)
        shard_sizes = {shard.name: shard.stat().st_size for shard in shards}

        if package_root.exists():
            shutil.rmtree(package_root)
        shutil.move(str(package_stage), str(package_root))
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    print(f"Release directory: {package_root}", flush=True)
    print(f"Runtime archive: {archive_name} ({runtime_sha})", flush=True)
    print(f"OpenTUI parsers: {parser_languages} languages, {parser_queries} queries", flush=True)
    print(f"Office Python: {office_manifest['version']} ({office_packages} packages)", flush=True)
    for shard in shards:
        print(f"Model shard: {shard.name} ({shard_sizes[shard.name]} bytes)", flush=True)
    return package_root


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo / "packaging/manifest.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=manifest["llama_cpp"]["artifacts"])
    parser.add_argument("--model", default=next(iter(manifest["models"])))
    parser.add_argument("--cache-dir", default=str(repo / "packaging/cache"))
    parser.add_argument("--dist-dir", default=str(repo / "dist"))
    parser.add_argument("--llama-gpu-archive", type=Path, default=None)
    parser.add_argument("--llama-gpu-cudart-archive", type=Path, default=None)
    build(parser.parse_args())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
