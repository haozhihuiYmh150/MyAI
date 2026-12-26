# Packaging Design

My AI separates **package production** from **offline runtime**.

## Responsibilities

| Area | Environment | Responsibility |
|---|---|---|
| Repository | GitHub | Source code, scripts, configuration templates and documentation |
| Packaging | Developer machine or CI | Download, verify and assemble third-party runtimes and one model |
| Distribution | GitHub Release, cloud drive or direct copy | Deliver the assembled offline package |
| Runtime | Target computer without network | Run the prebuilt package; never download or build |

The final user must not need Python, Node.js, Git, CMake, CUDA Toolkit or an internet connection.

The packaging machine must not choose a model based on its own hardware. It assembles the single 9B Q4 model declared for the package. The launcher on the target computer probes that computer and checks whether the packaged model fits. GitHub Actions runs the real 9B agent test on CPU on Linux, macOS, and Windows.

## Planned Repository Layout

```text
MyAI/
  docs/
    packaging.md
    models.md
    research.md
  launcher/
    windows/MyAI.bat
    macos/MyAI.command
    linux/MyAI.sh
  packaging/
    manifest.json
    download.py
    build.py
    verify.py
  config/
    opencode.json.template
  tests/
  README.md
```

`runtime/`, `models/`, `cache/` and `dist/` are build/output locations. Runtime binaries and model weights are not committed to Git.

## Build Pipeline

The planned local build command is:

```bash
python packaging/build.py --target windows-x64
```

The builder will eventually:

1. Read pinned versions and URLs from `packaging/manifest.json`.
2. Download OpenCode Desktop, llama.cpp, ripgrep and the GGUF model profiles declared for the package.
3. Verify every downloaded file with SHA256.
4. Assemble the platform package under `dist/`.
5. Copy the matching launcher and configuration.
6. Run package structure and offline smoke checks. Hardware selection is tested by the runtime test on the runner, not by the builder.
7. Write `SHA256SUMS` and a package manifest.

The first implementation will run locally. GitHub Actions can execute the same build command later; it should not introduce a second packaging implementation.

## Output

```text
dist/
  MyAI-Windows-x64/
    MyAI.bat
    runtime/
    models/
    config/
    licenses/
    manifest.json
    SHA256SUMS
  MyAI-Windows-x64.zip
  SHA256SUMS
```

The directory can be copied directly to a USB drive. The archive can be uploaded to a cloud drive or attached to a GitHub Release. Both are the same package, not separate builds.

## Model Distribution

The model is part of the final offline package, but is not committed to the repository. The builder must record:

- Model repository and revision
- Exact GGUF filename and quantization
- Model license and required notices
- File size and SHA256
- Required llama.cpp version
- Entry shard, if the model is distributed as standard GGUF shards

The first package uses one fixed model. There is no model downloader or model selector in the offline runtime.

## Release Policy

- Source and packaging scripts live in GitHub.
- Runtime packages are generated artifacts.
- GitHub Releases can publish small/medium artifacts and checksums.
- Large complete packages can also be mirrored to a cloud drive.
- A release must identify the exact source commit, dependency versions and model revision.
- A package update must not silently replace the model or runtime.

## Runtime Resource Budget

The launcher probes CPU, available DRAM and GPU memory before starting llama.cpp. It reserves headroom instead of letting llama.cpp consume every resource:

- CPU threads are capped at half the logical cores and at most 16.
- The RAM budget is at most 75% of available memory and leaves at least 2 GB free.
- A single NVIDIA GPU with the most free VRAM is selected when it meets the model minimum; `CUDA_VISIBLE_DEVICES` restricts llama.cpp to that GPU.
- The Linux CUDA 12.8 and Windows CUDA 12.4 llama.cpp assets include separately pinned `cudart` archives and SHA256 values in `packaging/manifest.json`. The Linux CUDA build requires glibc 2.38+; older systems automatically fall back to the CPU runtime.

## Current Status

Implemented:

- `packaging/download.py`, `packaging/verify.py`, `packaging/build.py`
- Linux/macOS shell launchers and Windows batch/PowerShell launchers
- Offline package assembly, `SHA256SUMS`, and zip creation
- Linux CPU package build, zip extraction, and one-click startup check

Still pending:

- Windows/macOS launcher runtime verification
- CUDA runtime verification on a host with glibc 2.38+
- ripgrep bundling and OpenCode Desktop GUI packaging
