# MyAI

## 让自己的电脑运行 AI 编程助手。

把发布文件下载到同一个文件夹，双击启动器。MyAI 可以在本机阅读代码、搜索整个项目、分析调用链，并在你确认后修改文件。

模型和推理服务都已配好，不用注册账号或申请 API Key。

**本地推理 · 无需订阅 · 离线可用 · 可复制到其他电脑**

**[下载 Windows x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.3-windows-x64) · [下载 Linux x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.3-linux-x64)** · [所有版本](https://github.com/haozhihuiYmh150/MyAI/releases)

标准版约 6.6 GB · 纯 CPU 或 NVIDIA GPU 加速 · [下载前检查](#下载前检查) · [性能实测](#性能实测)

<!-- 演示 GIF 放到 docs/demo.gif 后，取消下一行的注释。 -->
<!-- ![启动 MyAI，搜索项目代码并给出修改建议](docs/demo.gif) -->

---

## 为什么做 MyAI？

我一直觉得，使用本地 AI 不应该先变成一份部署工程。

在本机运行 AI 编程助手，通常要自己选模型、配推理服务、接上编程工具，还要准备代码搜索和语法高亮资源。有些依赖直到第一次搜索代码或显示代码块时才会下载。

MyAI 把这些准备工作放在打包时完成。启动器会自动解压运行环境、加载模型并连接编程工具。

## 不只是聊天框

启动后直接告诉 Agent 项目路径即可，也可以把项目副本放进默认工作区 `workspace/`；它会读取、搜索并处理本地文件：

> 帮我找到这个项目的启动入口，沿着调用链看看配置文件是怎么加载的。列出关键文件和函数，先不要改代码。

> 找出这个目录下所有调用 `foo()` 的位置，或分析这份报错日志，先给出修复方案。

> 给这段代码添加中文注释，再为项目补一份简短的 README。

MyAI 可以自己搜索和阅读本地代码，不需要你先挑出文件逐段粘贴到聊天框；访问工作区外目录或修改文件前会按权限设置询问。

## 下载前检查

标准版提供 Windows x64 和 Linux x64 两个版本。除约 6.6 GB 的下载文件外，本机还需要额外空间存放解压后的运行时缓存。

| 检查项 | 启动器的默认行为 |
|---|---|
| 系统内存 | 当前可用内存不足 7 GiB 时停止启动，提示 `INSUFFICIENT_DRAM`。即使使用显卡，也会先检查系统内存。 |
| NVIDIA 显卡 | 检测到单张显卡的空闲显存达到 8 GiB 时尝试 CUDA 加速。没有合适的显卡或 CUDA 启动失败时，改用 CPU。 |
| Linux CUDA 环境 | 需要 glibc 2.38 或更高版本。版本较低时改用 CPU。 |

**看的是当前可用容量，不是硬件标称容量。** 例如，装有 8 GB 内存的电脑，扣除系统和其他程序的占用后，未必能通过内存检查。通过检查也不代表模型一定能加载，或完成一次任务需要多久。

---

## 下载与启动

打开上方对应平台的下载页，展开 **Assets**。除 GitHub 自动生成的两个 `Source code` 源码包外，**把同一版本、同一平台的其余文件全部下载到同一个可写目录**，保留原文件名，无需手动解压。

- **Windows**：双击 `MyAI.bat`，保留同目录的 `MyAI.ps1`。
- **Linux 桌面**：如果包内有 `MyAI.desktop`，确认来源可信后右键选择「允许启动」或在属性中允许执行，再双击；没有该文件（例如旧版 `v0.1.2`）时使用终端方式。
- **Linux 终端**：运行 `bash ./MyAI.sh` 即可，无需 `chmod`。

首次启动会把 runtime 解压到本地缓存，之后启动会跳过解压；模型切片保持未压缩，直接从包目录加载。启动后进入 OpenCode 终端界面，模型列表中显示的模型名是 **`MyAI-9B`**。

### 包内有什么、为什么约 6.6GB？

| 内容 | 约占用 | 作用 |
|---|---:|---|
| 本地 AI 模型 | 约 5.8GB | 在电脑上完成推理，下载后无需再取模型 |
| llama.cpp 推理引擎、OpenCode、ripgrep、OpenTUI 语法资源、Launcher | 约 0.8GB | 提供完整离线运行环境 |
| 合计 | 约 6.6GB | 一次下载，可在兼容电脑之间复制复用 |

不需要额外安装 Python、Node.js 或 CUDA Toolkit，也不需要注册账号或购买 API 服务。DFlash 变体额外包含约 0.7GB draft 模型，CI 已覆盖 Linux/Windows 构建与启动测试；是否更快取决于硬件、上下文和任务类型。

---

## 性能实测

### 作者电脑：纯 CPU 与 RTX 3060 对照

<!-- local-benchmark:start -->
> 本区块由 `tests/render_local_benchmark.py` 从 `benchmarks/local/*.json` 自动生成。
> 尚无本机实测 JSON；运行脚本并放入 `benchmarks/local/` 后会自动更新。
<!-- local-benchmark:end -->

### GitHub Actions：纯 CPU 自动测试

下图来自 `main` 分支最近一次成功生成的测试报告。GitHub Actions 在无 GPU 的虚拟机上用 2 个推理线程运行 9B 模型，测试推理和 OpenCode 的文件读取、搜索操作。

![MyAI CPU benchmark](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.svg)

[查看原始 JSON](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.json) · [测试历史](https://github.com/haozhihuiYmh150/MyAI/tree/benchmarks/history)

首字延迟只计到收到首个内容块，不是完成整个任务的时间。虚拟机的 CPU 型号和负载可能变化，这组数据用于跟踪版本间的性能变化，不能据此推算个人电脑上分析调用链的耗时。

测试指标与脚本说明见 [docs/benchmark.md](docs/benchmark.md)。

## 把 AI 编程助手装进 U 盘

换到另一台同平台的电脑时，可以用 U 盘或共享目录把整套发布文件复制到本机的可写目录。启动器会在新电脑上自动准备运行环境，不用重新下载模型或配置推理服务。

---

## 离线与隐私

- 模型、运行时、OpenCode、ripgrep 和 tree-sitter 资源均随包提供；启动器会设置本机 `NO_PROXY` 并清理代理变量，但**不提供网络隔离或安全沙箱**。
- Agent 配置默认只启用本地 `llama.cpp` provider；`llama-server` 只监听 `127.0.0.1`。
- 默认权限：`read` 允许，其他操作和外部目录访问默认询问。
- MyAI 启动器生成的诊断日志记录硬件、版本、校验和生命周期信息，不记录 Prompt、模型回答、文档内容、密钥或完整路径，也不会主动上传。OpenCode 自身的会话历史可能保存在本地数据目录；详见 [docs/logging.md](docs/logging.md)。

## 当前状态

已验证：Linux/Windows flat release 构建与启动、CPU+CUDA 双后端及 GPU 失败回退 CPU、四个 CI 包（默认/DFlash）、OpenCode `read`/`grep` smoke test、23 种常用语言 OpenTUI 解析器离线预置、main CI 自动生成性能报告。

暂未完成/不承诺：macOS Metal 真机验证（暂不放入下载入口）、Windows 交互式体验长期稳定性、所有显卡/模型开箱即用、行业合规认证、扫描件 OCR 与复杂 Office 排版还原、glibc 2.38+ 以外老系统的 CUDA 加速。

---

<details>
<summary><strong>给开发者</strong></summary>

仓库只保存源码、脚本、配置和文档；模型和运行时二进制作为 Release 产物生成，不提交到 Git。

```text
MyAI/
  launcher/              # 平台启动器（当前发布 Linux/Windows）
  packaging/             # 下载、校验、切片、打包
    manifest.json
    opentui-parsers.json
    build.py
  docs/                  # 打包、研究、模型、日志等文档
  tests/                 # smoke test 与 benchmark
  .github/workflows/     # CI 与 Release 流程
```

本地构建示例：

```bash
python packaging/build.py --target ubuntu-x64 --model ornith-9b-q4
python packaging/build.py --target windows-x64-cpu --model ornith-9b-q4
python packaging/build.py --target ubuntu-x64 --model ornith-9b-q4-dflash
```

- push 到 `main` 或 PR：运行 `Real CPU Smoke` 和 `Offline Package Smoke`；main 成功后会更新 `benchmarks` 分支性能报告。
- 推送 `v*-windows-x64` / `v*-linux-x64` tag：运行 `Publish Release`，构建验证成功后创建 GitHub Release。
- 推荐流程：先 push `main` 等 CI 全绿，再推 tag 发布。

[打包设计](docs/packaging.md) · [模型说明](docs/models.md) · [调研记录](docs/research.md)

</details>

---

## 许可证

- MyAI 自身许可证待定
- llama.cpp：MIT
- OpenCode：MIT
- 第三方运行时和模型权重遵循各自许可证；发布前需保留对应许可证与 notices
