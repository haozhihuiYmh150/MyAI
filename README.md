# MyAI

## 把 AI 编程助手装进 U 盘。

在能联网的电脑上下载一次，把整个文件夹带到内网电脑。**即使断开外网，MyAI 也能在本机读代码、搜索整个项目，并在你确认后修改文件。**

不用注册账号、申请 API Key 或安装 Python 和 Node.js。本地推理无需订阅，也不按 Token 收费。

**[下载 Windows x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.2-windows-x64) · [下载 Linux x64 版](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.2-linux-x64)** · [所有版本](https://github.com/haozhihuiYmh150/MyAI/releases)

标准版约 6.6 GB · 支持纯 CPU 运行 · 可自动启用 NVIDIA GPU 加速 · [系统要求](#系统要求)

<!-- 演示 GIF 放到 docs/demo.gif 后，取消下一行的注释。 -->
<!-- ![断网后启动 MyAI，搜索项目代码并给出修改建议](docs/demo.gif) -->

---

## 为什么做 MyAI？

我一直觉得，使用本地 AI 不应该先变成一份部署工程。

在不能联网的电脑上使用 AI 编程助手，原本要自己选模型、配推理服务、接上编程工具，还要准备代码搜索和语法高亮资源。真正到了断网环境，往往第一次搜索代码才发现少了一个依赖，第一次渲染代码块才发现高亮解析器还要联网下载。

MyAI 把这些准备工作放在打包时完成。换到另一台同平台的电脑，复制目录即可，不用从头配置；没有合适的显卡，也能用 CPU 跑。

## 适合谁？

- **内网 / 隔离环境的开发工程师**：不能使用云端 Coding Agent，但希望在本机读代码、查调用链、改文件。
- **高校和实验室研究生**：实验机器不能联网，或每次换机器都要重新配置环境。
- **不想支付订阅费的个人开发者**：希望有一个不需要 API Key、不按 Token 计费的本地编程助手。
- **需要把 AI 带到多台电脑的团队**：用 U 盘或内网目录分发同一个绿色包。

如果单位对数据安全、审计或行业合规有明确要求，可以把本地推理作为方案的一部分，但 MyAI 本身不替代合规认证。

## 不只是聊天框

把项目副本放进 MyAI 包目录下的 `workspace/`，启动后可以直接让它处理本地文件：

> 帮我找到这个项目的启动入口，沿着调用链看看配置文件是怎么加载的。列出关键文件和函数，先不要改代码。

> 找出这个目录下所有调用 `foo()` 的位置，或分析这份报错日志，先给出修复方案。

> 给这段代码添加中文注释，再为项目补一份简短的 README。

MyAI 可以自己搜索和阅读本地代码，不需要你先挑出文件逐段粘贴到聊天框；修改文件前会按权限设置向你确认。

---

## 下载与启动

打开上方对应平台的下载页，展开 **Assets**。除 GitHub 自动生成的两个 `Source code` 源码包外，**把同一版本、同一平台的其余文件全部下载到一个目录**，保留原文件名。用 U 盘转移时，复制整个目录到目标电脑的可写位置。

- **Windows**：双击 `MyAI.bat`，保留同目录的 `MyAI.ps1`。
- **Linux 桌面**：确认来源可信后，右键 `MyAI.desktop` 选择「允许启动」或在属性中允许执行，再双击启动。
- **Linux 终端**：运行 `bash ./MyAI.sh` 即可，无需 `chmod`。

首次启动会把 runtime 解压到本地缓存，之后启动会跳过解压。模型切片保持未压缩，直接从包目录加载。启动后进入 OpenCode 终端界面，模型列表中显示的模型名是 **`MyAI-9B`**。

### 包内有什么

| 组件 | 作用 |
|---|---|
| MyAI Launcher | 检查环境、解压 runtime、启动/清理 llama-server、生成 OpenCode 配置 |
| llama.cpp `llama-server` | 加载本地 GGUF 模型，提供 OpenAI-compatible 接口 |
| OpenCode | 终端 Agent 界面，提供 read/grep/编辑等工具 |
| 本地模型 | 固定为 `MyAI-9B`，发布包不提供运行时模型商店 |
| ripgrep | 离线代码搜索，避免 OpenCode 运行时临时下载 |
| OpenTUI tree-sitter 资源 | 常用代码语言的离线语法高亮解析器和高亮查询 |

打包工具另支持 DFlash 变体包（额外包含约 0.7GB draft 模型）；CI 已覆盖 Linux/Windows 的构建与启动测试，是否更快取决于硬件、上下文和任务类型。

---

## 系统要求

| 项目 | 建议 |
|---|---|
| 系统 | Windows x64 / Linux x64 |
| 内存 | 建议至少 16GB 可用内存 |
| 磁盘 | 至少 8GB 可用空间 |
| GPU | 可选；NVIDIA GPU 建议至少 8GB 显存，自动尝试 CUDA |
| CPU | 可运行，但速度明显慢于 GPU |
| 首次启动 | 需要先解压 runtime，耗时比后续启动长 |

Linux CUDA 运行时需要 glibc 2.38+；更老的系统会自动记录 `cuda_unavailable` 并回退 CPU。macOS 暂未提供用户下载入口，Metal 真机验证后再发布。

## 为什么包体约 6.6GB？

因为下载的是一个完整的本地 AI，而不是一个还要联网取模型的客户端。

| 内容 | 约占用 | 用途 |
|---|---:|---|
| 本地 AI 模型 | 约 5.8GB | 在你的电脑上完成推理 |
| CPU/GPU 推理引擎、Agent、代码搜索与语法高亮资源 | 约 0.8GB | 提供完整离线运行环境 |
| 合计 | 约 6.6GB | 下载后无需再下载模型或运行时 |

不需要额外安装 Python、Node.js 或 CUDA Toolkit，也不需要注册账号或购买 API 服务；一次下载，可在兼容电脑之间复制复用。

## 性能实测

以下结果由 GitHub Actions 在无 GPU、2 个 CPU 线程下运行真实 9B 模型和 OpenCode Agent 自动生成；每次 push 到 `main` 后更新。

![MyAI CPU benchmark](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.svg)

[查看原始 JSON](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.json) · [测试历史](https://github.com/haozhihuiYmh150/MyAI/tree/benchmarks/history)

测试环境为 CI 虚拟机，CPU 型号与负载可能变化；结果用于了解纯 CPU 可用性，不代表所有设备或 GPU 性能。

---

## 离线与隐私

- 模型、运行时、OpenCode、ripgrep 和 tree-sitter 资源均随包提供，启动前设置本机 `NO_PROXY`，不依赖外网下载。
- Agent 配置默认只启用本地 `llama.cpp` provider；`llama-server` 只监听 `127.0.0.1`。
- 默认权限：`read` 允许，其他操作和外部目录访问默认询问。
- 每次启动创建独立日志目录，记录硬件、版本、校验和生命周期信息；不记录 Prompt、模型回答、文档内容、密钥、主机名、用户名、序列号、MAC 地址或完整路径，也不会自动上传。详见 [docs/logging.md](docs/logging.md)。

## 当前状态

已验证：

- Linux x64 / Windows x64 flat release 构建与启动
- CPU + CUDA 双后端打包，GPU 失败自动回退 CPU
- 四个 CI 包：默认 Linux/Windows + DFlash Linux/Windows
- OpenCode `read` / `grep` 工具 smoke test
- 离线预置 23 种常用语言的 OpenTUI tree-sitter 解析器
- main CI 自动生成 CPU 性能报告到 `benchmarks` 分支

暂未完成/不承诺：

- macOS Metal 真机验证（暂不放入用户下载入口）
- Windows 完整交互式体验的长期稳定性验证
- 所有显卡和所有模型的开箱即用、行业合规认证
- 扫描件 OCR、复杂 Office 排版还原
- CUDA 12.8 glibc 2.38+ 以外老系统的 GPU 加速

---

## 给开发者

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

---

## 许可证

- MyAI 自身许可证待定
- llama.cpp：MIT
- OpenCode：MIT
- 第三方运行时和模型权重遵循各自许可证；发布前需保留对应许可证与 notices
