# My AI 调研报告

调研日期：2026-12-25

## 1. 结论摘要

My AI 的定位是成立的：

- 本地/离线大模型有真实需求，不只是研究兴趣。
- Hugging Face 上下载量最高的 GGUF 模型集中在本地聊天、多模态和 uncensored 社区。
- U 盘便携 AI 已有项目验证需求，但多数偏聊天、Ollama 或功能堆叠的 AI Studio。
- “U 盘 + 完全离线预置 + llama.cpp + OpenCode Desktop + 单模型 + 双击即用”这个组合还没有明显的主流项目。
- 最接近该定位的 `Fandrarista0/opencode-llama-local-agent` 实际只有 README 和落地页，没有可运行实现。

## 2. 场景与需求

### 2.1 大模型推理的主要场景

| 场景 | 对 KV Cache / 本地推理的需求 |
|---|---|
| 在线推理 | 高，Prefix Cache 复用、多实例共享 |
| 多轮对话 | 高，长历史前缀复用 |
| Agent | 高，工具等待期间暂停、跨实例恢复 |
| PD 分离 | 高，Prefill/Decode 间传输 KV |
| RL Rollout | 中高，同 Prompt 多采样、环境交互 |
| SFT / Pretraining | 低，权重持续更新且需要反向传播 |

本地部署的核心动机通常不是替代 API，而是：

- 数据不离开设备或内网
- 离线可用
- 内容策略和模型行为可控
- 隐私和持久的个人 Agent
- 产品内置推理，不承担持续云端调用成本

### 2.2 Hugging Face 观察

通过 Hugging Face API 按 `filter=gguf` 查询下载量前 100 和点赞数前 40 的模型，观察结果：

- 前 100 中 `conversational` 标签约 75 个。
- `image-text-to-text` 约 54 个。
- `text-generation` 约 21 个。
- `uncensored` 约 25 个，`abliterated` 约 15 个。
- `vision` 约 18 个，`reasoning` 约 17 个。
- `coder` / `code` 约 7～10 个。
- 排名靠前的模型大量是 27B、35B-A3B 等量化模型，不只是 7B/8B。

需要注意：

- 下载量不等于独立用户或实际活跃调用量。
- GGUF 是模型格式，不只被 llama.cpp 使用，也可能被 Ollama、LM Studio、llama.cpp、stable-diffusion.cpp、audio.cpp 等消费。
- HF 数据只能说明社区兴趣和分发规模，不能证明企业生产推理量。

初步判断：

- 个人/社区的真实需求主要在私有聊天、多模态、uncensored/角色扮演/创作。
- Coding Agent、推理模型、RAG embedding/reranker、语音也有明确但较小的需求。
- 本地 Small Model 用于文档分析、摘要、抽取和自动化是可行的，但高风险结论仍需人工复核。

## 3. 产品层次：AI Studio、Ollama、llama.cpp

```text
AI Studio          ← 面向用户的应用 / GUI
   └── Ollama      ← 本地模型运行时 + 模型管理 + API 服务
          └── llama.cpp 或类似推理引擎  ← 模型计算
```

- **AI Studio**：产品层 GUI，可能封装 Ollama、llama.cpp 或其他后端；本身不是推理引擎。
- **Ollama**：模型管理 + daemon + HTTP API + 自动硬件适配；使用简单，但额外层更多。
- **llama.cpp**：底层 C/C++ 推理引擎，直接加载 GGUF，提供 `llama-cli` 和 `llama-server`。

My AI 选择 llama.cpp 的原因：

- 依赖少、易做离线便携包
- `llama-server` 提供 OpenAI-compatible API
- 对模型、上下文、KV Cache、GPU offload 参数控制更直接
- 不需要模型仓库、daemon 或运行时下载机制
- 单模型场景下不需要 Ollama 的模型管理层

## 4. 邻近项目调研

### 4.1 `techjarves/Uncensored-Local-Studio`

链接：https://github.com/techjarves/Uncensored-Local-Studio

- 约 2.2k star，MIT。
- 真实实现，且比 My AI 范围更大：便携 Node.js + 浏览器 UI + llama.cpp + stable-diffusion.cpp + whisper.cpp + Kokoro TTS。
- 其前身 `USB-Uncensored-LLM` 已标记 deprecated，说明 U 盘本地 AI 确实有人用。
- 首次 setup 需要联网下载后端，模型不在 setup 阶段下载，而是在应用内下载/导入。

可参考：

- `scripts/config/llm-backends.json`：按平台/GPU 维护 llama.cpp release 资产清单。
- `scripts/setup/setup-llama.ps1` / `.sh`：硬件检测、backend 选择、CUDA runtime、版本 stamp、失败回退。
- `windows.bat` / `linux.sh` / `mac.sh`：首次检查、repair 模式、动态端口、退出清理。
- exFAT/FAT32 不支持 symlink 时的目录切换 fallback。
- `scripts/server/serve.cjs`：GPU/VRAM 探测、backend 选择、自动 GPU layers、下载与错误检查。

不适合直接照搬：

- 功能过重，不符合 My AI 单模型、零命令、极简定位。
- 首次运行仍需联网准备组件。
- 启动脚本会强杀固定端口进程，可能误杀其他服务。
- 浏览器 UI + 便携 Node 的形态和 OpenCode Desktop 不同。

### 4.2 `isthatseyi/portable-ai`

链接：https://github.com/isthatseyi/portable-ai

- 约 5 star，AGPL-3.0。
- 真实实现：Electron + 内嵌 Ollama，exFAT U 盘，Windows/macOS 便携运行。
- 偏聊天、文档和视觉，不是 Coding Agent。
- 使用 Ollama 而非 llama.cpp。

可参考：

- `getPortableRoot()`：Windows 使用 `PORTABLE_EXECUTABLE_DIR`，macOS 从 app 内可执行文件反推根目录，兼容用户直接运行内部 exe。
- app ready 前用 `app.setPath()` 重定向 Electron `userData`、缓存、日志等到便携目录。
- 动态扫描端口（11434～11440），避免冲突。
- spawn 时设置 `cwd` 为二进制目录，并把 `lib` 加入 `PATH` / `DYLD_LIBRARY_PATH`，保证 CUDA/Metal 依赖加载。
- macOS：`chmod +x` + `xattr -rd com.apple.quarantine`；exFAT 不保留执行位。
- 退出时 `taskkill /F /T /PID` 或 SIGTERM/SIGKILL 清理进程。
- Go 根启动器 `scripts/launcher/main.go`：只做路径解析和启动，`-H=windowsgui`，嵌入 icon/version，避免可疑的进程隐藏行为。
- GitHub Actions 在真实 Windows/macOS runner 上打包，并用 `PORTABLEAI_SMOKE=1` 对解压后的包做启动 smoke test。
- 固定 Ollama 版本并校验 SHA256。

注意：

- AGPL-3.0，不能直接复制代码到许可证不兼容的项目。
- 没有真正完成 Windows 签名，macOS 只有 ad-hoc 签名，仍依赖用户手动处理安全提示。
- 依赖 Ollama 和较大的模型管理层，不符合 My AI 的极简方向。

### 4.3 `Fandrarista0/opencode-llama-local-agent`

链接：https://github.com/Fandrarista0/opencode-llama-local-agent

- 约 1 star。
- 仓库实际只有 `README.md` 和 `index.html`。
- 没有启动器、打包脚本、安装程序或可运行实现。
- README 中的 `curl install`、winget、brew、多模型热切换等功能没有代码支撑。

结论：定位最接近，但基本只是概念/落地页，不能作为技术参考。

### 4.4 strata-relic

- 链接：https://github.com/KyokoTanaami/strata-relic
- MIT；Strata 的 CUDA 分支，目标是在 12GB RTX 3060 上跑 Qwen4-35B-A3B
- 技术点：VRAM/RAM/SSD 分层、DFlash2 block/tree 验证、suffix copy、exact low-bit kernel
- 详细记录见 `docs/strata-relic.md`；暂不迁移，等 DFlash/DFlash2 实验后再评估
- KV 卸载、MFlashKV 参考、3060 12GB 显存预算与预取设想见 `docs/kv-cache.md`

### 4.5 其他邻近项目

| 项目 | 观察 |
|---|---|
| `renvder/llama.cpp-portable-windows` | 双击 `.bat`，自动检测 GPU 并下载 llama.cpp 构建，浏览器聊天；首次需要联网 |
| `SaeedAngiz1/USB-Stick-LLM` | llamafile + GGUF + PowerShell 生成 `.bat`；极简脚本 |
| `dongsheng123132/u-dsh-deepseek-harness-portable` | Windows/macOS exFAT 便携 DeepSeek Harness；不是 llama.cpp + OpenCode |
| `iffiX/neutrino` | 一键桌面部署本地 AI 应用/Agent；不是 U 盘便携形态 |
| `zylon-ai/private-gpt` | 本地私有 RAG/工具 API；偏服务端部署 |

## 5. 可借鉴的技术设计

### 5.1 启动器和便携路径

- 运行目录不能假设是 U 盘根目录；根据启动器位置或显式环境变量推断。
- 首次运行复制到本地用户目录，或明确把所有可写数据放到便携目录。
- 只做路径解析、检测、启动和清理，不做隐藏进程、反射加载等可疑行为。
- 启动器嵌入图标和版本信息，降低 Defender/SmartScreen 误报。

### 5.2 硬件与后端选择

- 先检测 GPU 厂商/型号/显存，再选择打包的 backend。
- 同时提供 CPU/Vulkan 兜底，避免驱动不匹配直接失败。
- 后端版本固定并记录 stamp；升级前保留旧版本可用。
- 根据可用显存设置 GPU offload 层数、上下文和 KV Cache 量化参数。

### 5.3 exFAT / macOS 兼容

- exFAT 不保留 Unix 可执行位：复制后执行 `chmod +x`。
- macOS 可能带 quarantine：需要处理 `com.apple.quarantine`，否则 Gatekeeper 可能阻止。
- exFAT 不支持 symlink：跨平台打包要避免符号链接，或提供目录切换 fallback。
- Windows 路径可能含空格、中文、括号：所有路径必须正确引用。

### 5.4 OpenCode 离线依赖

- OpenCode 本体是自包含二进制/Desktop 应用，不需要用户安装 Node/Python。
- 但缺少 `rg` 时，OpenCode 源码逻辑会尝试从 GitHub 下载 ripgrep，离线必须预置。
- 需要禁用或验证：自动更新、遥测、provider 包下载、LSP 自动下载、插件/MCP 在线安装。
- OpenCode Desktop 是 Electron 应用，体积比 CLI 大，但适合小白双击使用。

### 5.5 进程生命周期

- llama-server 只监听 `127.0.0.1`。
- 使用动态端口，避免固定端口冲突。
- 健康检查通过后再启动 OpenCode Desktop。
- 退出时终止自己启动的子进程；避免误杀其他服务。
- 记录日志，但不要默认上传或打印敏感内容。

### 5.6 构建与测试

- 固定 llama.cpp、OpenCode、ripgrep 和模型版本。
- 对运行时和模型做 SHA256 校验。
- CI 在真实 OS runner 上打包，并在干净目录解压后做断网规模测试。
- 至少测试：首次启动、GPU/CPU 切换、端口冲突、退出清理、长上下文、工具调用。

## 6. 风险与待验证问题

1. **签名与系统安全策略**
   - Windows：SmartScreen、Defender、AppLocker/WDAC、EDR。
   - macOS：Gatekeeper、quarantine、签名和公证。
   - 企业受管机器不应建议用户绕过策略，需要 IT 白名单或签名包。

2. **OpenCode Desktop 的离线配置**
   - 需要确认桌面版如何读取本地 provider 配置、能否完全禁用更新/遥测。
   - 需要确认 Desktop 是否依赖 WSL、Shell、外部工具或首次运行的 provider 安装。

3. **单模型硬件适配**
   - 一个 7B/8B Q4 模型能兜底，但在 5090 上无法发挥硬件。
   - 是否需要按硬件档位出多个发布包，需要实测决定。

4. **模型能力**
   - 小模型做文档摘要/抽取可行，但工具调用稳定性、长上下文、结构化输出需要基准测试。
   - 高风险场景不能全自动，需要人工确认和结果校验。

5. **模型许可证**
   - llama.cpp、OpenCode 的许可证不覆盖模型权重。
   - 发布包含模型前必须确认模型许可证允许再分发。

6. **文档处理边界**
   - 纯文本/Markdown/代码最容易；PDF 扫描件 OCR、Word/Excel 复杂排版、表格处理会显著增加依赖。
   - 首版应控制范围，不承诺完整 Office 自动化。

### 6.1 金融受管终端反馈

一位非技术背景的金融从业者反馈：公司的电脑隔一段时间就会进行“全机扫描加密”。按金融行业常见配置推测，这通常不是单一功能，而是统一的终端安全/桌面管理套件，可能同时包含：

- 杀毒/EDR 周期性全盘扫描
- 桌面管理、保密检查或合规扫描
- 文件透明加密或全盘磁盘加密
- USB 外设管控、外发/DLP 管控
- 违规外联或网络访问控制

对 My AI 的影响：

- **U 盘更适合作为分发介质，不适合作为运行目录**：受管终端可能禁止未授权 U 盘或阻止从可移动介质运行程序；模型从 U 盘读取也可能被审计。
- **大模型文件会被周期性重复扫描**：5～20GB 的 GGUF 会增加全盘扫描的 I/O 和耗时；不应每次启动重新解压模型或释放临时可执行文件。
- **便携/未签名 exe 更容易触发告警**：启动器、便携 CUDA runtime、自解压包和临时释放二进制都可能触发 EDR/SmartScreen。
- **透明加密可能增加首次加载开销**：模型和运行文件落到本地加密盘后，读取需要经过加密驱动；模型通常只加载一次，主要影响启动阶段。
- **不能依赖用户点击“允许”绕过**：金融受管机器通常由 IT 策略控制，正确路径是签名离线包、IT 审批/白名单和本地固定路径部署。

结论：金融客户有真实离线需求，但“U 盘绿色版双击就跑”不太可能成为强管控终端的主路径。更现实的形态是：

```text
U 盘/网盘仅作为传输介质
  -> 签名离线安装包
  -> IT 扫描、审批、白名单
  -> 安装到本地受管目录
  -> 固定模型、只读、hash 校验、不联网
```

首版可以继续服务个人、普通内网和非强管控环境，但应预留“离线预部署包”和签名分发的设计。

## 7. 下一步验证

1. 在断网 Windows 虚拟机中验证：解压包 -> 双击 -> llama-server 启动 -> OpenCode Desktop 连接本地模型 -> 退出释放进程。
2. 确认 OpenCode Desktop 本地 provider 的配置方式和持久化路径。
3. 选一个支持 tool calling 的 7B/8B 模型做文档/代码任务基准。
4. 设计启动器最小接口和 `manifest.json` 格式。
5. 评估 Windows 签名渠道（开源签名计划或托管签名）和 macOS 公证成本。
6. 再决定是否扩展到 Linux/macOS 以及多硬件档位发布包。
7. 在带 EDR、透明加密或外设管控的受管终端环境验证安装、全盘扫描影响和启动流程，单独设计 IT 预部署方案。
