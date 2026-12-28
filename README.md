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

我希望在一台连不上外网的电脑上，也能像打开普通软件一样用上 AI 编程助手。

在公司内网或实验室里，代码可能不能发给云端服务。自己部署本地模型，又要选模型、配推理服务、接上编程工具。有时直到断网后第一次搜索代码，才发现还缺一个依赖。

MyAI 把这些准备工作放在打包时完成。**一个目录里就有模型、编程助手、代码搜索工具和常用语言的语法高亮资源。** 换到另一台同平台的电脑，复制目录即可，不用从头配置。没有合适的显卡，也能用 CPU 跑。

## 接手一个陌生项目，从哪里看起？

把项目副本放进 MyAI 包目录下的 `workspace/`，启动后直接问：

> 帮我找到这个项目的启动入口，沿着调用链看看配置文件是怎么加载的。列出关键文件和函数，先不要改代码。

MyAI 可以自己搜索文件、阅读相关代码。你不必先挑出几十个文件，再把它们逐段贴进聊天框。看完分析，还可以接着问：

> 如果配置文件不存在，用户会看到什么？给我一个更清楚的错误提示，先展示修改方案。

---

## 下载与启动

### 1. 下载

打开上方对应平台的下载页，展开 **Assets**。除 GitHub 自动生成的两个 `Source code` 源码包外，**把同一版本、同一平台的其余文件全部下载到一个目录**，保留原文件名。用 U 盘转移时，把整个目录复制到目标电脑的可写位置。

每个包通常包含：

```text
MyAI.bat + MyAI.ps1                 # Windows 启动文件
MyAI.sh + MyAI.desktop             # Linux 脚本和桌面入口（旧版只有脚本）
MyAI-*.runtime.tar.gz               # 首次启动自动解压的运行时
*.gguf                              # 模型切片（默认 4 片）
runtime.env                         # 模型入口、版本和资源限制
manifest.json                       # 文件校验和与包信息
SHA256SUMS                          # Release 校验文件
```

### 2. 启动

- **Windows**：双击 `MyAI.bat`，保留同目录的 `MyAI.ps1`。
- **Linux 桌面**：如果包中包含 `MyAI.desktop`，将它和 `MyAI.sh` 放在一起。确认来源可信后，右键选择「允许启动」或在属性中允许执行，再双击 `MyAI.desktop`。
- **Linux 终端**：如果桌面环境不支持该入口、双击打开了文本编辑器，或使用旧版包，在包目录运行 `bash ./MyAI.sh` 即可，无需 `chmod`。
- macOS：双击 `MyAI.command`（实验性，尚未完成真机验证）

首次启动会把 runtime 解压到本地缓存，之后启动会跳过解压。模型切片保持未压缩，直接从包目录加载。

### 3. 开始使用

启动成功后进入 OpenCode 终端界面，在本地工作区里让 Agent 阅读代码、搜索文件或修改项目。模型列表中显示的模型名是 **`MyAI-9B`**。

---

## 系统要求

| 项目 | 建议 |
|---|---|
| 系统 | Windows x64 / Linux x64；macOS 暂未充分验证 |
| 内存 | 建议至少 16GB 可用内存 |
| 磁盘 | 至少 8GB 可用空间 |
| GPU | 可选；NVIDIA GPU 建议至少 8GB 显存，自动尝试 CUDA |
| CPU | 可运行，但速度明显慢于 GPU |
| 首次启动 | 需要先解压 runtime，耗时比后续启动长 |

Linux CUDA 运行时需要 glibc 2.38+；更老的系统会自动记录 `cuda_unavailable` 并回退 CPU。

---

## 包内有什么

| 组件 | 作用 |
|---|---|
| MyAI Launcher | 检查环境、解压 runtime、启动/清理 llama-server、生成 OpenCode 配置 |
| llama.cpp `llama-server` | 加载本地 GGUF 模型，提供 OpenAI-compatible 接口 |
| OpenCode | 终端 Agent 界面，提供 read/grep/编辑等工具 |
| 本地模型 | 默认固定为 `MyAI-9B`，发布包不提供运行时模型商店 |
| ripgrep | 离线代码搜索，避免 OpenCode 运行时临时下载 |
| OpenTUI tree-sitter 资源 | 常用代码语言的离线语法高亮解析器和高亮查询 |

### DFlash 变体

打包工具支持独立的 DFlash 变体包，使用 DFlash draft 进行推测解码；CI 已覆盖 Linux/Windows 构建与启动测试。是否更快取决于硬件、上下文和任务类型，普通包保持默认 MTP 配置。

---

## 离线与隐私

MyAI 默认把运行时和外部网络隔离：

- 模型、`llama-server`、OpenCode、ripgrep、tree-sitter 语言资源均随包提供
- 启动器在启动前设置本机 NO_PROXY，并避免依赖外网下载
- Agent 配置默认只启用本地 `llama.cpp` provider
- `llama-server` 只监听 `127.0.0.1`
- 默认权限：`read` 允许，其他操作和外部目录访问默认询问

注意：首次启动需要准备好完整包；CPU 模式速度有限；“离线可用”不等于对所有模型/硬件/插件生态做兼容性承诺。

### 日志

每次启动创建独立 session 日志，记录硬件、后端选择、版本、校验和生命周期信息。日志不会记录 Prompt、模型回答、文档内容、密钥、主机名、用户名、序列号、MAC 地址或完整路径，也不会自动上传。详见 [docs/logging.md](docs/logging.md)。

---

## 当前状态

已验证：

- Linux x64 / Windows x64 flat release 构建与启动
- CPU + CUDA 双后端打包，GPU 失败自动回退 CPU
- 四个 CI 包：默认 Linux/Windows + DFlash Linux/Windows
- OpenCode `read` / `grep` 工具 smoke test
- 离线预置 23 种常用语言的 OpenTUI tree-sitter 解析器
- 模型列表显示名统一为 `MyAI-9B`
- 模型按 <2GiB 切片，启动器自动加载首个切片并发现其余切片

暂未完成/不承诺：

- macOS Metal 真机验证
- Windows 完整交互式 TUI/桌面体验的长期稳定性验证
- 所有显卡和所有模型的开箱即用
- 扫描件 OCR、复杂 Office 排版还原、行业合规认证
- CUDA 12.8 glibc 2.38+ 以外老系统的 GPU 加速

---

## 给开发者

仓库只保存源码、脚本、配置和文档；模型和运行时二进制作为 Release 产物生成，不提交到 Git。

```text
MyAI/
  launcher/              # 三平台启动器
  packaging/             # 下载、校验、切片、打包
    manifest.json
    opentui-parsers.json
    build.py
  docs/                  # 打包、研究、模型、日志等文档
  tests/                 # 本地 smoke test
  .github/workflows/     # 离线包测试与 Release 流程
```

本地构建示例：

```bash
python packaging/build.py --target ubuntu-x64 --model ornith-9b-q4
python packaging/build.py --target windows-x64-cpu --model ornith-9b-q4
python packaging/build.py --target ubuntu-x64 --model ornith-9b-q4-dflash
```

CI 流程：

- push 到 `main` 或 PR：自动运行 `Real CPU Smoke` 和 `Offline Package Smoke`
- 推送 `v*-windows-x64` / `v*-linux-x64` tag：运行 `Publish Release`，构建验证成功后创建 GitHub Release
- 推荐流程：先 push `main` 等 CI 全绿，再推 tag 发布

[打包设计](docs/packaging.md) · [模型说明](docs/models.md) · [调研记录](docs/research.md)

---

## 许可证

- MyAI 自身许可证待定
- llama.cpp：MIT
- OpenCode：MIT
- 第三方运行时和模型权重遵循各自许可证；发布前需保留对应许可证与 notices
