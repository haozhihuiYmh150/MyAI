# MyAI

## 让自己的电脑运行 AI 编程助手。

把发布文件下载到同一个文件夹，双击启动器。Windows 使用浏览器界面；Linux 优先打开浏览器，无图形环境或 Web 服务启动失败时回退到终端界面。MyAI 可以在本机阅读代码、搜索整个项目、分析调用链，并在你确认后修改文件。

模型和推理服务都已配好，不用注册账号或申请 API Key。

**本地推理 · 无需订阅 · 离线可用 · 可复制到其他电脑**

**[下载 Ubuntu 22.04 x64 预发布版 RC1](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.0-rc1-linux-x64)** · 约 6.7 GB · [下载前检查](#下载前检查) · [性能实测](#性能实测) · [启动步骤](#下载与启动)

Windows 版尚未发布。[发布进度、TODO 与已知问题](docs/known-issues.md)

<!-- 演示 GIF 放到 docs/demo.gif 后，取消下一行的注释。 -->
<!-- ![启动 MyAI，搜索项目代码并给出修改建议](docs/demo.gif) -->

---

## 为什么做 MyAI？

我一直觉得，使用本地 AI 不应该先变成一份部署工程。所以我把模型、推理服务和编程工具打包在一起，让启动器完成配置。

## 不只是聊天框

告诉 MyAI 项目路径，或把项目副本放进 `workspace/`，就可以直接提问：

> 帮我找到这个项目的启动入口，沿着调用链看看配置文件是怎么加载的。列出关键文件和函数，先不要改代码。

> 找出这个目录下所有调用 `foo()` 的位置，按文件分组。

> 给这段代码添加中文注释，再为项目补一份简短的 README。

也能离线处理办公任务。发布页提供 `MyAI-Examples.zip`，内含四个与自动测试共用同一套数据的案例：Redis 源码分析、销售数据分析、财务对账和合同审阅。每个案例自带 `任务说明.txt`，选择对应的 `工作区` 即可复现；详见 [E2E 测试](docs/e2e.md)。

## 下载前检查

**不确定电脑能不能跑？先做预检，不用下载模型。**

- **Windows**：将 [MyAI-check-env.bat](launcher/windows/MyAI-check-env.bat) 和 [MyAI-check-env.ps1](launcher/windows/MyAI-check-env.ps1) 下载到同一目录，双击 `.bat`。
- **Linux**：将 [MyAI-check-env.desktop](launcher/linux/MyAI-check-env.desktop) 和 [MyAI-check-env.sh](launcher/linux/MyAI-check-env.sh) 下载到同一目录；右键 `.desktop` 选择「允许启动」后双击，或运行 `bash ./MyAI-check-env.sh`。

点击文件链接后选择 **Download raw file**。结果会显示内存、磁盘和显存的总量与当前余量，并估计会用 CPU 还是 NVIDIA GPU。可直接截图；Linux 没有可用的弹窗工具时，请看终端输出。

预检通过不保证模型能加载或运行速度。[如何看懂检测结果](docs/usage.md#怎么看预检结果)

## 性能实测

<!-- local-benchmark:start -->

<!-- local-benchmark:end -->

<details>
<summary>查看 GitHub Actions 纯 CPU 测试（2 个推理线程）</summary>

测试使用 9B 模型和 OpenCode。首字延迟只计到首个内容块。虚拟机负载会变化，结果用于比较版本，不能预测你的电脑分析调用链要多久。

![MyAI CPU benchmark](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.svg)

[查看原始 JSON](https://raw.githubusercontent.com/haozhihuiYmh150/MyAI/benchmarks/latest.json) · [测试历史](https://github.com/haozhihuiYmh150/MyAI/tree/benchmarks/history)

</details>

## 下载与启动

1. 打开 [Releases](https://github.com/haozhihuiYmh150/MyAI/releases)，选择与你的系统对应的 `windows-x64` 或 `linux-x64` 版本，展开 **Assets**。
2. 跳过 `Source code` 源码包和可选的 `MyAI-check-env` 预检脚本。**其余文件全部下载到同一个可写目录，保留原文件名，无需手动解压。** `MyAI-Examples.zip` 是可选演示数据包，按需下载即可。
3. Windows 双击 `MyAI.bat`。Linux 确认来源可信后，右键 `MyAI.desktop` 选择「允许启动」再双击，或在目录中运行 `bash ./MyAI.sh`。新版启动窗口会预填上次的工作区，并根据显存和可用模型推荐 MTP 或 DFlash，确认后点击「启动」。RC1 仍使用首次启动文件夹选择器。详见[启动说明](docs/usage.md)。

首次启动会自动解压运行环境，需要额外磁盘空间。启动后默认打开浏览器。Web 服务启动失败时，Linux 默认回退到终端 TUI，Windows 会报错退出。换电脑时，可用 U 盘或共享目录复制同平台的发布文件。[包内容与迁移说明](docs/usage.md#包里有什么)

---

## 离线与隐私

默认使用本地模型，读取工作区内的文件无需确认，访问外部目录或修改文件前会询问。**离线可用不等于网络隔离**，MyAI 不提供安全沙箱。

启动器不会主动上传诊断日志。OpenCode 可能在本机保存会话历史。[日志说明](docs/logging.md) · [运行机制与验证范围](docs/usage.md#运行机制与验证范围)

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

- 非纯文档的 `main` 推送或 PR 会触发 CPU、标准包和独立的 DFlash 测试；标准包在 `main` 测试成功后更新 `benchmarks` 分支性能报告。
- 推送 `v*-windows-x64` / `v*-linux-x64` tag：运行 `Publish Release`，构建验证成功后创建 GitHub Release。
- 推荐流程：先 push `main` 等 CI 全绿，再推 tag 发布。

[打包设计](docs/packaging.md) · [模型说明](docs/models.md) · [性能测试与自动制表](docs/benchmark.md) · [E2E 测试](docs/e2e.md) · [调研记录](docs/research.md)

</details>

---

## 许可证

- MyAI 自身许可证待定
- llama.cpp：MIT
- OpenCode：MIT
- 第三方运行时和模型权重遵循各自许可证；发布前需保留对应许可证与 notices
