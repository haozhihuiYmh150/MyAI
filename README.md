# My AI

> 开源、免费、完全离线、双击即用的本地 AI Agent 工作台。

当前已具备扁平 release 打包、权重切片、运行时自动解压和 Linux/Windows CPU 离线启动脚本；以下为 v0.1 设计目标与当前状态。

My AI 的目标是把本地大模型和 Agent 工具做成一个可复制、可离线交付的便携包：放到 U 盘或内网目录，复制到目标电脑后双击启动，不需要联网，不需要手敲命令。

## 定位

My AI 面向隔离网络、隐私敏感和希望完全控制数据的场景，例如：

- 内网开发机、实验环境和个人离线电脑
- 不允许调用外部 API 的医院、金融、政企内网机器
- 需要使用本地模型做代码阅读、文档分析和自动化任务的用户

它不是：

- 模型商店或模型管理器
- 又一个聊天应用
- 依赖云端 API 的 Coding Agent
- 面向所有硬件的通用推理平台

首版只关注一件事：把一个经过验证的模型、一个 Agent 前端和完整的离线运行时，以最简单的方式交付到目标机器。

## 核心原则

1. **离线优先**：运行时不需要网络，不自动下载模型、ripgrep、LSP、插件或 provider 包。
2. **单模型确定性**：一个发布包只固定一个模型，不提供运行时模型选择；高级用户可在配置中替换。
3. **双击即用**：用户只需要复制目录并双击启动器，不进入终端、不输入命令。
4. **可审计、可控制**：Agent 的能力、权限、日志和退出清理必须清晰。
5. **保留专业出口**：默认体验极简，同时保留 `advanced/` 配置和 CLI 入口给专业用户。

## 目标架构

```text
My AI Launcher
   ├── 校验/复制到本地运行目录
   ├── 检测系统、GPU、显存和可用内存
   ├── 启动 llama-server（127.0.0.1，动态端口）
   ├── 等待健康检查
   ├── 生成/预置 OpenCode Desktop 本地 provider 配置
   ├── 启动 OpenCode Desktop
   └── 退出时关闭子进程、释放显存
```

组件职责：

| 组件 | 职责 |
|---|---|
| My AI Launcher | 便携入口、环境检测、进程生命周期、配置生成 |
| llama.cpp `llama-server` | 加载单一 GGUF 模型，提供 OpenAI-compatible API |
| OpenCode Desktop | Agent GUI、工具调用、文件读写和交互 |
| 单模型 GGUF | 固定的经过验证的本地模型 |
| ripgrep / 必要运行时 | OpenCode 离线运行所需工具 |

## 仓库结构

仓库只维护源码、脚本、配置模板和文档，不提交运行时二进制或模型权重。

```text
MyAI/
  docs/                 # 调研、模型评测、打包和日志设计
  launcher/             # 最终用户使用的跨平台启动脚本
  packaging/            # 开发者使用的联网制作工具
  config/               # 配置模板
  tests/                # 本地和离线 smoke test
  README.md
```

`packaging/` 负责把 OpenCode、llama.cpp、ripgrep 和声明的模型档位组装成最终扁平 release 目录；模型切片保持未压缩，运行时打包为 `*.runtime.tar.gz` 并在首次启动时自动解压到本地缓存。`dist/` 属于构建输出，不进入 Git。

## 制作与发布

开发者在有网络的环境制作完整离线包，普通用户只接触最终成品：

```text
Git 仓库 + packaging/
          ↓
下载、校验、组装、测试
          ↓
dist/MyAI-Windows-x64/
          ├── 直接复制到 U 盘
          └── 压缩后上传网盘/GitHub Release
```

详细设计见 [docs/packaging.md](docs/packaging.md)，日志约定见 [docs/logging.md](docs/logging.md)。

## 发布包形态

每个平台的离线包只在根目录放对应的启动脚本：Windows 用 `MyAI.bat`，macOS 用 `MyAI.command`，Linux 用 `MyAI.sh`。以 Windows 为例：

```text
MyAI/
  MyAI.bat                       # Windows 双击入口
  MyAI.ps1
  MyAI-Windows-x64.runtime.tar.gz # 首次启动自动解压到本地缓存
  Ornith-1.5-9B-Q4_K_M-00001-of-00004.gguf
  Ornith-1.5-9B-Q4_K_M-00002-of-00004.gguf
  Ornith-1.5-9B-Q4_K_M-00003-of-00004.gguf
  Ornith-1.5-9B-Q4_K_M-00004-of-00004.gguf
  runtime.env                    # 模型入口切片、版本和资源限制
  manifest.json                  # 版本、文件校验和、模型切片信息
  SHA256SUMS
```

U 盘格式建议 exFAT 或 NTFS。运行时优先复制到本地用户目录，避免 U 盘速度、只读权限和 exFAT 执行权限问题。

每次启动创建独立的 session 日志目录，硬件报告、模型选型、校验结果、llama-server 和 OpenCode 生命周期日志集中保存在同一处，方便问题追踪。

日志只从源头写入常规硬件和生命周期字段，不记录 Prompt、模型回答、文档内容、账号密钥、主机名、用户名、序列号、MAC 地址或完整路径；不会自动上传。详见 [docs/logging.md](docs/logging.md)。

## 运行流程

1. 开发者在联网环境制作完整离线包，并上传 GitHub Release 或网盘。
2. 用户下载完整离线包到 U 盘。
3. 将完整目录复制到目标电脑，双击对应平台的启动脚本。
4. 启动器检查文件校验和，必要时复制到本地运行目录。
5. 启动器检测 GPU/显存；选择打包的 CUDA/Vulkan/CPU 后端。
6. 启动 `llama-server`，只监听 `127.0.0.1`。
7. 健康检查通过后，自动写入本地模型 provider 配置。
8. 启动 OpenCode Desktop。
9. 用户退出时关闭 llama-server 和子进程。

## 首版范围

首版建议只支持：

- Windows、macOS、Linux 的脚本入口，优先验证 Windows x64
- NVIDIA GPU 优先，CPU 兜底
- OpenCode Desktop GUI
- 一个固定的、支持 tool calling 的本地模型
- 纯文本、Markdown、代码文件的分析和编辑
- 可选 PDF 文本提取

暂不承诺：

- 扫描件 OCR
- 复杂 Word/Excel 排版还原
- 直接操作医院/金融核心业务系统
- 所有显卡和模型的开箱即用
- 医疗、金融合规认证

## 硬件与模型策略

运行时只有一个模型；发布时可以根据硬件档位准备不同包，但启动器自动选择，不让用户选择：

| 档位 | 目标硬件 | 示例模型档位 |
|---|---|---|
| 通用/CPU | CPU、8～12GB 内存 | 7B/8B Q4_K_M |
| GPU 标准版 | 12GB+ 显存 | 8B 较高量化或 14B Q4 |
| GPU 高配版 | 24GB+ 显存 | 27B/35B MoE Q4 |

第一版建议选一个 7B/8B Q4_K_M 的 agentic/coding 模型，保证 CPU 可兜底，同时在 3060/5090 上可用。具体模型需经过工具调用和长上下文测试后再固定。

候选模型、量化体积、评测矩阵和最终选择记录见 [docs/models.md](docs/models.md)。

## 离线与依赖处理

离线包必须预先处理：

- OpenCode Desktop 本体和 provider 配置
- `rg.exe` / `rg`，避免 OpenCode 运行时从 GitHub 下载 ripgrep
- OpenTUI tree-sitter 常见语言解析器（`.wasm`）与高亮查询（`.scm`），避免 TUI 渲染代码块时联网下载或长时间空白
- llama.cpp 对应后端和必要的 CUDA runtime
- 模型 GGUF 和许可证文本
- Windows VC++ runtime 检测与离线安装包（视目标环境）
- 关闭或显式处理自动更新、遥测、LSP 自动下载、插件/MCP 在线安装

不能假设“把二进制放进 U 盘就完全离线可用”，需要在断网机器上做完整启动测试。

## 安全默认值

Agent 可以执行 Shell 和修改文件，必须默认保守：

- `llama-server` 只监听 `127.0.0.1`
- 默认限制在工作目录
- 写文件和执行命令前确认
- 不静默访问网络
- 清晰记录启动、退出和 Agent 操作日志
- 不绕过企业 AppLocker/WDAC/EDR 策略

## 路线图

### M0 文档与仓库

- 产品定位、调研报告、基础目录结构
- 制作环境和运行环境分离
- `docs/packaging.md` 记录离线包制作和分发方案
- 许可证和第三方依赖清单

### M1 Windows 离线 MVP

- 本地 packaging builder：下载、校验、组装完整离线包
- Windows 启动器：检测、启动 llama-server、启动 OpenCode Desktop、退出清理
- 单模型离线包
- 断网虚拟机 smoke test
- 发布包 SHA256 和基础使用说明

### M2 文档与代码工作流

- 预置 Agent 配置和常用任务模板
- PDF 文本提取
- 基础权限和工作区限制
- 日志与错误提示

### M3 分发质量

- Windows 代码签名
- GitHub Actions 构建和真实环境 smoke test
- 版本校验、许可证清单、可复现构建说明

### M4 跨平台分发优化

- Linux AppImage/打包脚本
- macOS 签名/公证或明确的 Gatekeeper 说明

## 调研摘要

详细的场景分析、Hugging Face 观察和其他项目调研见 [docs/research.md](docs/research.md)。

当前结论：

- U 盘本地 AI 和便携 Coding Agent 都有邻近项目，但“OpenCode Desktop + llama.cpp + 完全离线单模型 + 双击即用”还没有明显的主流占位。
- 现有便携项目大多偏聊天、Ollama 或功能堆叠的 AI Studio，且很多首次运行仍需联网准备。
- 最值得参考的实现细节来自 `Uncensored-Local-Studio` 和 `portable-ai`，具体见调研文档。

## 许可证

- llama.cpp：MIT
- OpenCode：MIT
- 具体模型权重：单独遵循模型许可证，需在发布前确认
- 第三方参考项目：只参考设计和实现思路，不直接复制不兼容许可证的代码

My AI 自身的许可证待定。
