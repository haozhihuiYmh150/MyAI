# MyAI

> 离线、便携、双击即用的本地 AI Coding Agent。

MyAI 把 **本地模型、OpenCode 终端 Agent、llama.cpp 和离线运行环境** 打包成一个绿色目录。

把它复制到 U 盘、内网机器或离线电脑，双击启动器就能使用：**不需要安装 Python/Node，不需要 API Key，不需要外网**。

[下载 Release](https://github.com/haozhihuiYmh150/MyAI/releases) · [打包设计](docs/packaging.md) · [模型说明](docs/models.md) · [调研记录](docs/research.md)

---

## 为什么是 MyAI

| 特点 | 说明 |
|---|---|
| 零安装、绿色便携 | 整个目录复制即用，不写系统安装目录，不依赖本机开发环境 |
| 离线优先 | 模型、运行时、ripgrep、语法高亮解析器都随包提供 |
| 无需 API Key | 默认只连接本机 `127.0.0.1` 的 llama.cpp 服务 |
| GPU 优先、CPU 兜底 | 自动探测 NVIDIA GPU 并尝试 CUDA；不可用或启动失败时自动回退 CPU |
| 一个目录完成交付 | flat release，模型切片与启动器放在同一目录，适合 U 盘/内网分发 |
| 面向真实代码工作 | 内置 `read` / `grep` / 文件编辑等 Agent 工具，工作区可配置 |
| 可审计 | 每次启动有独立日志目录，记录硬件、模型、校验和生命周期信息 |
| 默认保守 | 只监听本机，写文件/执行命令默认询问，外部目录访问默认询问 |

适合的场景：

- 内网开发机、隔离环境、实验室和个人离线电脑
- 不允许把代码发送到云端 API 的团队
- 想把一个可以直接运行的本地 Coding Agent 放进 U 盘的人

它不是一个模型商店、通用聊天客户端或云端 API 套壳。

---

## 下载与启动

### 1. 下载

打开 [Releases](https://github.com/haozhihuiYmh150/MyAI/releases)，选择对应平台，并把该 Release 下的**全部文件下载到同一个目录**：

- Windows x64：`MyAI-Windows-x64`（另有 `MyAI-Windows-x64-DFlash` 变体，是否发布以 Releases 为准）
- Linux x64：`MyAI-Linux-x64`（另有 `MyAI-Linux-x64-DFlash` 变体，是否发布以 Releases 为准）
- macOS arm64：已提供启动器和打包配置，但尚未完成真实 macOS 机器验证

每个包通常包含：

```text
MyAI.bat / MyAI.sh / MyAI.command   # 启动入口
MyAI-*.runtime.tar.gz               # 首次启动自动解压的运行时
*.gguf                              # 模型切片（默认 4 片）
runtime.env                         # 模型入口、版本和资源限制
manifest.json                       # 文件校验和与包信息
SHA256SUMS                          # Release 校验文件
```

### 2. 启动

- Windows：双击 `MyAI.bat`
- Linux：在包目录执行 `./MyAI.sh`（如果没有执行权限：`chmod +x MyAI.sh`）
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

详细构建与扁平包格式见 [docs/packaging.md](docs/packaging.md)。

---

## 许可证

- MyAI 自身许可证待定
- llama.cpp：MIT
- OpenCode：MIT
- 第三方运行时和模型权重遵循各自许可证；发布前需保留对应许可证与 notices
