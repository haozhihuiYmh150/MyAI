# MyAI 使用指南

## 怎么看预检结果

从 [首页](../README.md#下载前检查) 下载脚本，或在对应版本的 Release Assets 中查找 `MyAI-check-env` 文件。旧版本可能不附带脚本。预检不下载模型，也不会留下结果文件。

| 检查项 | 如何判断 |
|---|---|
| 系统与 CPU | 发布包面向 Windows x64 和 Linux x86_64。脚本显示 CPU 型号、逻辑核数和预计推理线程数。 |
| 系统内存 | 标准包默认检查**当前可用内存**，不足 7 GiB 时停止启动并报告 `INSUFFICIENT_DRAM`。即使使用 GPU 也要通过这项检查。 |
| 磁盘 | 预检按当前工作目录所在分区的可用空间估算，低于 10 GiB 会提示不通过。这是下载和解压的预留量，不是启动器的硬性门槛。若下载目录和运行时缓存不在同一分区，请分别检查空间。 |
| NVIDIA GPU | 通过 `nvidia-smi` 检查空闲显存，单张卡达到 8 GiB 时尝试 CUDA。不能合并多张卡的空闲量。找不到合适的卡或 GPU 启动失败时，启动器会尝试 CPU。 |
| Linux glibc | 当前包的 CUDA 后端按 glibc 2.38 及以上判断。版本较低时跳过 CUDA，尝试 CPU。这不是所有 llama.cpp 构建的统一要求。 |

例如，装有 8 GB 内存的电脑在系统和其他应用占用一部分后，可用量可能不足 7 GiB。关闭不需要的应用再测一次，能看到余量变化。预检不能代替实际加载模型和运行任务。

Windows 使用弹窗显示结果。Linux 下载 `MyAI-check-env.desktop` 与 `MyAI-check-env.sh` 到同一目录，右键 `.desktop` 选择「允许启动」后双击；桌面环境可使用 `zenity`、`kdialog`、`yad`、`xmessage` 或 `gxmessage` 显示结果。没有图形环境或这些工具时，运行 `bash ./MyAI-check-env.sh` 在终端查看。

## Web GUI、回退与退出

默认启动模式是 `MYAI_UI=auto`：Launcher 会在 `127.0.0.1` 上启动 `opencode web`，打开浏览器里的 OpenCode Web 界面；如果当前环境没有可用桌面/浏览器，或 Web 服务启动失败，会自动回退到终端 TUI。可用环境变量强制模式：

- `MYAI_UI=cli`：直接进入终端 TUI。
- `MYAI_UI=web`：只启动 Web，启动失败直接报错，方便诊断或测试。
- `MYAI_UI=auto` 或不设置：先尝试 Web，失败回退 CLI。

Web 服务只监听本机 `127.0.0.1`。**关闭浏览器标签页不会停止后台服务**；需要退出时关闭启动它的终端窗口，或按 `Ctrl+C`。正常退出会由 Launcher 清理 `opencode web` 和 `llama-server`；强制杀进程可能留下后台进程。`MYAI_CHECK=web` 可用于只检查 Web 服务是否能启动后退出。

## 选择工作区

默认工作区是发布目录内的 `workspace/`。也可以用 `MYAI_WORKSPACE` 环境变量指定。普通用户不需要手写配置：在有图形环境的系统上首次启动时（未设置上述变量且没有 `config/workspace`），Launcher 会弹出系统文件夹选择框（Linux 使用 `zenity`、`kdialog` 或 `yad`，Windows 使用系统文件夹对话框），鼠标选择项目根目录后会保存到 `config/workspace`，以后直接使用；取消则使用默认 `workspace/`。没有图形环境、CI 或 `MYAI_CHECK` 诊断模式会跳过弹框。

需要更换目录时，运行 `MyAI-set-workspace.sh`（Linux 桌面对应 `MyAI-set-workspace.desktop`）或双击 `MyAI-set-workspace.bat`（Windows），重新选择后覆盖 `config/workspace`。路径不存在时会报 `WORKSPACE_NOT_FOUND`，不会静默回退。日志只记录 `workspace_source`，不记录完整路径。

## 包里有什么

| 标准版内容 | 下载大小 | 用途 |
|---|---:|---|
| GGUF 模型分片 | 约 5.8 GB | 在本机推理，OpenCode 中显示为 `MyAI-9B` |
| 运行时压缩包、启动器和配置 | 约 0.85 GB | 包含 llama.cpp、OpenCode、ripgrep、OpenTUI 语法资源，以及内置 Python 3.12 办公环境 |
| 合计 | 约 6.7 GB | 不含解压后的本机缓存 |

无需另装 Python、Node.js 或 CUDA Toolkit。内置 Python 3.12 已随包提供 `openpyxl`（读写 `.xlsx`）、`python-docx`（读写 `.docx`）、`lxml` 和标准库 `csv`/`json`/`sqlite3`，适合离线处理销售表格、财务清单和合同文档；不包含 `pandas`、`numpy` 或 OCR。Launcher 会把该 Python 放到 `PATH` 前面，并通过 `home/.config/opencode/AGENTS.md` 告知助手可用的工具。DFlash 变体另带约 0.7 GB 的草稿模型，速度取决于硬件、上下文和任务，详见[模型说明](models.md)。

首次启动会校验并解压运行时到发布目录内的 `.myai/runtime/`。随后命中同一版本的缓存时会跳过解压。日志写入 `logs/`；工作区默认是 `workspace/`（可用文件夹选择框改为其他目录，选择结果保存在 `config/workspace`）；OpenCode 主目录写入 `home/`。Launcher 会把 OpenCode 的 HOME、XDG config/data/cache/state（以及 Windows 的 APPDATA/LOCALAPPDATA）重定向到 `home/`，并把 `TMPDIR`/`TEMP`/`TMP` 指向 `.myai/tmp/`；生成的 `opencode.json` 也写到 `home/.config/opencode/opencode.json`，通过 `OPENCODE_CONFIG` 传入并禁用项目级配置，因此不会再向工作区写入配置文件，OpenCode 的配置、会话数据和日志（包括该版本使用的 `opencode.db`，如有）都落在发布目录内。模型分片不会解压或合并，运行时直接从发布目录加载，不能只保留第一个分片。

Windows 的 `MyAI.bat` 需要同目录的 `MyAI.ps1`。Linux 桌面若没有「允许启动」选项，或旧包没有 `MyAI.desktop`，可在发布目录运行 `bash ./MyAI.sh`，无需 `chmod`。

迁移到同平台的另一台电脑时，复制原始发布文件即可，新电脑会自行准备缓存。不要把用过的 `home/`、`workspace/`、`logs/`、`config/workspace` 或 `.myai/` 一并分发给别人，以免带出会话、项目文件、诊断信息或旧缓存。

## 运行机制与验证范围

启动器只配置本机 `llama.cpp` 模型服务，`llama-server` 监听 `127.0.0.1`。启动器清理常用代理变量并设置 `NO_PROXY`，不阻止其他程序联网，也不替代单位的网络管控或合规认证。

启动器的诊断日志记录硬件、版本、校验和启停状态，不记录提问、模型回答、文档内容、密钥或完整路径。OpenCode 会话历史与启动器日志是两回事，详见[日志说明](logging.md)。

Linux 和 Windows 的 CI 分别覆盖标准包和 DFlash 包的构建、CPU 启动、OpenCode `read` / `grep` 工具调用、23 种语言的 OpenTUI 解析器预置，以及内置 Office Python 的 `.xlsx`/`.docx`/CSV/SQLite 读写自检。Linux CI 还会用 Playwright 验证 OpenCode Web API 与界面，并用 `tests/launcher_ui_smoke.py` 验证启动器优先启动 Web、Web 启动失败回退 CLI、无图形环境跳过 Web 的分支以及工作区选择结果保存；Windows CI 用 `tests/launcher_windows_smoke.py` 验证工作区配置、Web 优先启动和 Web 启动失败回退 CLI。`main` 分支的标准包测试还会生成[性能报告](../README.md#性能实测)。这些检查不能证明特定显卡的 CUDA 性能、GPU 失败回退在所有机器上都有效，或 Windows 交互界面长期稳定。

macOS Metal 尚待真机验证。项目不承诺兼容任意模型和显卡，也不以扫描件 OCR 或复杂 Office 排版还原为目标。
