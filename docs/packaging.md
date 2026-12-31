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

The packaging machine must not choose a model based on its own hardware. It assembles the single 9B Q4 model declared for the package. The launcher on the target computer probes that computer and checks whether the packaged model fits. GitHub Actions runs the real 9B agent test on CPU on Linux and Windows.

## Planned Repository Layout

```text
MyAI/
  docs/
    packaging.md
    models.md
    research.md
  launcher/
    windows/MyAI.bat
    windows/MyAI-check-env.bat
    windows/MyAI-check-env.ps1
    macos/MyAI.command
    linux/MyAI.sh
    linux/MyAI-check-env.sh
    linux/MyAI-check-env.desktop
  packaging/
    manifest.json
    opentui-parsers.json
    download.py
    build.py
    verify.py
  config/
    opencode.json.template
  tests/
  README.md
```

`cache/` and `dist/` are build/output locations. Runtime binaries and model weights are not committed to Git; the final flat release layout is generated under `dist/`.

## Build Pipeline

The local build command is:

```bash
python packaging/build.py --target windows-x64-cpu
```

The builder:

1. Reads pinned versions and URLs from `packaging/manifest.json` and `packaging/opentui-parsers.json`.
2. Downloads llama.cpp, OpenCode CLI, ripgrep, OpenTUI tree-sitter parsers/queries and the upstream GGUF model.
3. Verifies every downloaded file with SHA256.
4. Splits the model with `llama-gguf-split` into shards under the 2 GiB release-asset limit.
5. Packages the runtime tree, including the OpenTUI tree-sitter cache, into a compressed `*.runtime.tar.gz` archive and records its SHA256 and ID.
6. Writes a flat platform release directory with launchers, runtime archive, model shards, `runtime.env`, `manifest.json`, and `SHA256SUMS`.

The launcher auto-extracts the runtime archive on first start into a local cache directory and skips extraction on subsequent runs. Model shards stay uncompressed and are loaded directly from the release/USB directory; `llama-server -m` receives the first shard and discovers the rest.

OpenCode's TUI uses bundled parsers only for Markdown/JavaScript/TypeScript; other languages fetch tree-sitter `.wasm` grammars and `.scm` queries from GitHub. The builder preinstalls a pinned common-language set (Python, C, C++, Rust, Go, Java, Kotlin, C#, Bash, JSON, YAML, TOML, Make, Diff, HTML, CSS, XML, Vue, Ruby, PHP, Lua, Scala, Swift) from `packaging/opentui-parsers.json`. The launcher seeds them into `$XDG_DATA_HOME/opentui/tree-sitter` with a runtime-ID marker so the offline runtime never needs to download syntax assets.

## Output

```text
dist/
  MyAI-Windows-x64/
    MyAI.bat
    MyAI.ps1
    MyAI-check-env.bat
    MyAI-check-env.ps1
    MyAI-Windows-x64.runtime.tar.gz
    Ornith-1.5-9B-Q4_K_M-00001-of-00004.gguf
    Ornith-1.5-9B-Q4_K_M-00002-of-00004.gguf
    Ornith-1.5-9B-Q4_K_M-00003-of-00004.gguf
    Ornith-1.5-9B-Q4_K_M-00004-of-00004.gguf
    runtime.env
    manifest.json
    SHA256SUMS
```

This directory is the final USB-drive layout and is flat: there are no `runtime/` or `models/` subdirectories in the release directory. For GitHub Releases, publish one platform per tag (for example `v0.1.0-windows-x64`) so the release asset list matches the USB root exactly.

## Model Distribution

The model is part of the final offline package, but is not committed to the repository. The builder must record:

- Model repository and revision
- Exact GGUF filename and quantization
- Model license and required notices
- Source file size and SHA256
- Split shard filenames, sizes and SHA256 values
- Entry shard (`-00001-of-0000N.gguf`) and total shard count
- Required llama.cpp version

Model shards are not compressed; quantized GGUF data has little lossless compression headroom. Only the smaller runtime tree is compressed as `*.runtime.tar.gz`.

The first package uses one fixed model. There is no model downloader or model selector in the offline runtime.

## Release Policy

- Source and packaging scripts live in GitHub.
- Runtime packages are generated artifacts.
- GitHub Releases can publish small/medium artifacts and checksums.
- Large complete packages can also be mirrored to a cloud drive.
- A release must identify the exact source commit, dependency versions and model revision.
- A package update must not silently replace the model or runtime.

## Ubuntu CUDA runtime releases

Offline CI, DFlash CI and the Linux product release all use `bash packaging/package_ubuntu.sh` (optionally `--model ornith-9b-q4-dflash`). It downloads two assets with `gh` and checks both against the committed `packaging/ubuntu-cuda.lock` before packaging. Missing assets or a bad lock stop the build. Keep old runtime releases for rebuilding older tags.

1. For the first rollout, land `.github/workflows/ubuntu-cuda.yml` on `main` **before** switching the consumers. Run **Publish Ubuntu CUDA Runtime** on `main` with revision `r1`. This builds in the Ubuntu 22.04 CUDA 12.8 container and checks glibc. The dependency is a prerelease (`runtime-b11418-ubuntu22-cuda12.8-r1`), separate from the latest product release.
2. Copy the four lines from the successful workflow summary (tag, `build_fingerprint` and two SHA256 entries) into `packaging/ubuntu-cuda.lock`. Commit it with the consumer changes. Use the summary from the build, not a checksum fetched alongside the downloads.
3. Run both smoke workflows on that commit before tagging a product release. To change build flags or refresh the runtime, publish a new revision (`r2`, etc.) and update the lock. Existing tags are never overwritten. A llama.cpp or CUDA version change also requires updating the tag and filename checks.

Before downloading, all three consumers compare `python3 packaging/cuda_fingerprint.py` with the lock. The fingerprint covers the manifest's llama.cpp version, pinned AMD64 CUDA image, full build script (including source commit, CMake flags, SM targets and CCCL) and glibc checker. Even comment changes in those scripts require a new revision. Model and launcher changes do not. A mismatch stops packaging; only manual dispatch builds a new runtime. The fingerprint identifies the recipe, not live apt repository versions. Archive hashes pin the actual binaries.

## Runtime Resource Budget

The launcher probes CPU, available DRAM and GPU memory before starting llama.cpp. It reserves headroom instead of letting llama.cpp consume every resource:

- CPU threads are capped at half the logical cores and at most 16.
- The launcher requires the model's `cpu_min_dram_gb` (7 GB available memory for the 9B package) before starting; 16 GB physical memory is recommended.
- The runtime smoke budget is capped at 75% of available memory and leaves at least 2 GB free.
- Each platform release carries both GPU and CPU llama.cpp runtimes: Linux/Windows include `llama-cuda` + `llama-cpu`; macOS includes `llama-metal` (used with CPU fallback).
- The launcher probes the GPU backend first (CUDA on Linux/Windows, Metal on macOS). It tries GPU when an NVIDIA GPU with at least 8 GiB free VRAM is available; `-ngl auto --fit on` enables mixed CPU/GPU offload.
- A single NVIDIA GPU with the most free VRAM is selected when it meets the model minimum; `CUDA_VISIBLE_DEVICES` restricts llama.cpp to that GPU.
- The bundled Linux CUDA runtime supports glibc 2.35+. Older systems log `cuda_unavailable` and fall back to the bundled CPU runtime.
- If GPU startup fails or the GPU cannot be used, the launcher retries with the CPU runtime (`-ngl 0 --fit off`).
- The Windows CUDA 12.4 artifacts and Linux CPU artifact remain pinned in `packaging/manifest.json`; the independent Linux CUDA build uses the same pinned llama.cpp `b11418` source.

## CUDA Architecture Policy

The Linux release build pins the CUDA architecture list explicitly instead of inheriting llama.cpp's upstream defaults. It keeps the upstream native targets and drops only the Maxwell/Pascal/Volta PTX targets:

```cmake
-DCMAKE_CUDA_ARCHITECTURES="75-virtual;80-virtual;86-real;89-real;90-virtual;120a-real"
```

| Target | GPU family | Build form | Policy |
|---|---|---|---|
| SM 86 | Ampere consumer, including RTX 3060 | Native cubin | Primary target |
| SM 89 | Ada, RTX 40 | Native cubin | Supported |
| SM 120a | Blackwell, RTX 50 | Native cubin | Supported |
| SM 75 | Turing, RTX 20 / some GTX 16 | PTX, JIT at first use | Best effort |
| SM 80 | Ampere datacenter, A100 | PTX, JIT at first use | Best effort |
| SM 90 | Hopper, H100/H200 | PTX, JIT at first use | Best effort |

Maxwell (SM 50), Pascal (SM 61) and Volta (SM 70) are intentionally omitted. The 9B Q4_K_M weights are about 5.38 GiB; with q8_0 KV, 8 GiB is only a minimum attempt threshold and 12 GiB is the practical target for longer contexts. Maxwell and Pascal have no suitable modern consumer target with enough VRAM and expose weak FP16/no tensor-core capability; Volta is datacenter-only for this product. These GPUs can still use the bundled CPU runtime.

Native cubins are limited to SM 86/89/120a to control build time and package size. Older supported generations remain available through PTX, with a first-use JIT cost. Compiling only SM 86 would make the release smaller, but would drop native support for RTX 40/50, so it is not used.

## Current Status

Implemented:

- `packaging/download.py`, `packaging/verify.py`, `packaging/build.py`
- Linux/macOS shell launchers and Windows batch/PowerShell launchers
- Flat platform release directory with `SHA256SUMS` and resolved `manifest.json`
- Sharded GGUF output (`llama-gguf-split`) and shard loading in launchers
- Unified per-platform release with CPU + CUDA runtime (Linux/Windows) and Metal + CPU fallback (macOS)
- GPU probe with `-ngl auto --fit on` mixed offload and CPU fallback
- Compressed runtime archive with launcher auto-extraction to local cache
- Linux/Windows CPU flat release build and one-click startup check
- `MYAI_CHECK=agent`: Linux uses `opencode run`; Windows uses bundled Python and `opencode serve` on loopback to verify completed `read` and `grep` outputs from session history.
- ripgrep 16.0.0 bundling; launchers add the extracted `rg` directory to `PATH`
- OpenTUI tree-sitter parser bundling (23 common languages); launchers seed `$XDG_DATA_HOME/opentui/tree-sitter`

Still pending:

- macOS launcher runtime verification
- Windows Web-only browser verification on a physical machine
- CUDA runtime verification on a host with glibc 2.35+
- Optional OpenCode Desktop packaging, see `docs/desktop.md`
