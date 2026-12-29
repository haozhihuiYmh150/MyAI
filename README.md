# MyAI

## 把 AI 编程助手装进 U 盘。

下载一次，把文件夹复制到目标电脑。**即使没有互联网，MyAI 也能在本机读代码、搜索整个项目，并在你确认后修改文件。**

不用注册账号、申请 API Key 或安装 Python 和 Node.js；本地推理无需订阅，也不按 Token 收费。

**[下载 Windows x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.3-windows-x64) · [下载 Linux x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.3-linux-x64)** · [所有版本](https://github.com/haozhihuiYmh150/MyAI/releases)

标准版约 6.6 GB · 支持纯 CPU 运行 · 可自动启用 NVIDIA GPU 加速 · [系统要求](#系统要求)

<!-- 演示 GIF 放到 docs/demo.gif 后，取消下一行的注释。 -->
<!-- ![断网后启动 MyAI，搜索项目代码并给出修改建议](docs/demo.gif) -->

---

## 为什么做 MyAI？

我一直觉得，使用本地 AI 不应该先变成一份部署工程。

在不能联网的电脑上使用 AI 编程助手，原本要自己选模型、配推理服务、接上编程工具，还要准备代码搜索和语法高亮资源。真正到了断网环境，往往第一次搜索代码才发现少了一个依赖，第一次渲染代码块才发现高亮解析器还要联网下载。

MyAI 把这些准备工作放在打包时完成。换到另一台同平台的电脑，复制目录即可，不用从头配置；没有合适的显卡，也能用 CPU 跑。

## 不只是聊天框

启动后直接告诉 Agent 项目路径即可，也可以把项目副本放进默认工作区 `workspace/`；它会读取、搜索并处理本地文件：

> 帮我找到这个项目的启动入口，沿着调用链看看配置文件是怎么加载的。列出关键文件和函数，先不要改代码。

> 找出这个目录下所有调用 `foo()` 的位置，或分析这份报错日志，先给出修复方案。

> 给这段代码添加中文注释，再为项目补一份简短的 README。

MyAI 可以自己搜索和阅读本地代码，不需要你先挑出文件逐段粘贴到聊天框；访问工作区外目录或修改文件前会按权限设置询问。

## 适合谁？

- **内网 / 隔离环境的开发工程师**：不能使用云端 Coding Agent，但希望在本机读代码、查调用链、改文件。
- **高校和实验室研究生**：实验机器不能联网，或每次换机器都要重新配置环境。
- **不想支付订阅费的个人开发者**：希望有一个不需要 API Key、不按 Token 计费的本地编程助手。
- **需要把 AI 带到多台电脑的团队**：用 U 盘、内网共享目录或组织允许的方式分发绿色包。

如果单位对数据安全、审计或行业合规有明确要求，可以把本地推理作为方案的一部分，但 MyAI 本身不替代合规认证。

---

## 下载与启动

打开上方对应平台的下载页，展开 **Assets**。除 GitHub 自动生成的两个 `Source code` 源码包外，**把同一版本、同一平台的其余文件全部下载到一个目录**，保留原文件名。把整个目录复制到目标电脑的可写位置。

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

## 系统要求

| 项目 | 建议 |
|---|---|
| 系统 | Windows x64 / Linux x64 |
| 内存 | 建议 16GB 物理内存；启动检查最低约 7GB 可用内存 |
| 磁盘 | 至少 8GB 可用空间 |
| GPU | 可选；NVIDIA GPU 至少 8GB 剩余可用显存时尝试 CUDA，否则回退 CPU |
| CPU | 可运行，但速度明显慢于 GPU |
| 首次启动 | 需要先解压 runtime，耗时比后续启动长 |

Linux CUDA 运行时需要 glibc 2.38+；更老的系统会自动记录 `cuda_unavailable` 并回退 CPU。macOS 暂未提供用户下载入口，Metal 真机验证后再发布。

## 性能实测

以下为最近一次成功的 `main` CI 结果，由 GitHub Actions 在无 GPU、2 个 CPU 线程下运行真实 9B 模型和 OpenCode Agent 生成。

![MyAI CPU benchmark](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.svg)

[查看原始 JSON](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.json) · [测试历史](https://github.com/haozhihuiYmh150/MyAI/tree/benchmarks/history)

首字延迟取流式响应首个内容块；CI 虚拟机 CPU 型号与负载可能变化，结果用于了解纯 CPU 可用性，不代表所有设备或 GPU 性能。

## FAQ

### 内网电脑禁止使用 U 盘，还能用吗？

可以，前提是单位允许通过其他方式导入并运行软件。U 盘只是分发方式之一，也可以使用内网共享目录、文件传输系统或光盘；MyAI 不依赖 USB 设备，也不绕过任何安全管控。严格禁用 USB 且没有其他导入渠道时，需要先走单位的合规流程。

### 没有独立显卡可以使用吗？

可以，启动器会自动使用 CPU。CPU 速度明显慢于 GPU，具体耗时见上方性能实测；建议关闭占用内存的程序后再启动。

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
