# MyAI 0.1.0 发布进度与已知问题

更新：2027-01-01（北京时间）。优先发布 Ubuntu 22.04 x64；Windows 单独验收。

## Ubuntu RC1 实机验收

- [x] [Linux RC1](https://github.com/haozhihuiYmh150/MyAI/releases/tag/v0.1.0-rc1-linux-x64)（`3426f08`）已发布为预发布版，16 个附件已在目标机下载并校验。
- [x] Ubuntu 22.04.5 / RTX 3060 12 GB：CUDA 一键启动、Agent read（8.94 秒）、grep（3.48 秒）及强制 CPU 回退通过。基准生成速度 GPU 38.62、CPU 10.29 tok/s，峰值显存 10.46 GiB。这是基准测试，不能据此判断 E2E 是否通过。
- [x] 已取回 Redis SSE 批次 `redis-sse.vkRBaaFo` 的报告、日志和 MP4。720 秒超时时 OpenCode 已到 `step=29`，llama-server 仍在生成，随后取消请求。未进入评分。录像 723.56 秒，时长校验通过；报告统计解码 16.80 tok/s，MTP 接受率 73.38%。
- [x] Redis 30 分钟诊断 `diagnostic.o0et5u6k`：926.79 秒交付，34 步、55 次工具调用，19 次 read 未见完全相同的参数。`server.c` 主要是连续分段读取。录像 932.84 秒，时长校验通过。
- Redis 诊断严格评分未通过：主链 8/9，漏 `lookupKeyReadWithFlags`；必需项 5/6，将 `src/commands/get.json` 写成 `src/commands.def`。保留两次结果，继续下一例。
- [x] 销售分析 `diagnostic.197d1lcu`：Agent 使用包内 Python 3.12.16，读取 541,909 行数据。1,320 秒超时，未评分（18 步、19 次工具调用）。录像 1,325.44 秒，时长校验通过，MTP 接受率 59.89%，退出后 GPU 空闲。
  - 约 17 分 40 秒才写出 `compute.py`。先后修复空商品描述和国家排名解包错误，第三次运行输出结果时已约 20 分 08 秒。未见缺包报错。
  - 对照 `expected.json`，控制台的六项汇总、前九个月、商品前十编号及金额、国家前五及金额均匹配。月表误用 `2011-110` 和 `2011-111`，两个月均为零。超时前未见写入 `report.md` 或重新打开交付文件核验。以上只核对了轨迹，不是正式评分。
  - [ ] 对齐测试提示中的 `销售统计口径说明.md` 和工作区的 `accounting_rules.md`。本次首次读取失败，随后已找到正确文件。
- [ ] 本轮 Ubuntu 验收仅跑 Redis 和销售分析：各交付一份自动评测报告和一条自然语言 Web 演示视频。财务、合同和 Windows CI/发布暂缓。
- [ ] 新启动窗口和运行时需要新候选包。查清 Linux 离线包失败原因，复验 Ubuntu CI 和实机；旧版 RC1 附件不包含新逻辑，不能直接复用。

## Office Python（本轮候选包已加入）

- [x] 核心：`pandas`、`numpy`、`matplotlib`、`Pillow`、`pypdf`、`python-pptx`。
- [x] 同步锁定传递依赖（`python-dateutil`、`tzdata`、`contourpy`、`cycler`、`fonttools`、`kiwisolver`、`packaging`、`pyparsing`、`XlsxWriter` 等），分别准备 Ubuntu/Windows CPython 3.12 wheel 与 SHA256。
- [ ] CI 构建后用 `office_smoke.py` 实际验证 `.xlsx`、`.docx`、CSV、SQLite、PNG、PDF、PPTX 读写；`matplotlib` 固定 `Agg` 后端。

## 测试机：复用现有心跳

- [x] `tests/record_diagnostic.py` 已部署。指定 `--heartbeat-repo` 时，每 30 秒及结束时更新并暂存 `myai_status.json`，由现有心跳约每 5 分钟推送一次。已从 GitHub 读取运行摘要。完整 `events.jsonl`、回答和视频留在测试机。
- [ ] 验收：SSH 不可用时仍能读到新进度和最终结果；可区分过期状态、未评分和评分失败。仅用于测试机，不随离线包分发。

## main CI（`2f38d09`）

| 工作流 | 实测结果 | TODO |
|---|---|---|
| [Offline Package Smoke](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52997773761) | Windows 通过，Linux 失败 | 查 Linux job 日志和 runner 状态 |
| [Real CPU Smoke](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52997773858) | Ubuntu 通过，Windows 在 9B 推理和 OpenCode read 步骤失败 | 查失败日志，另做 Windows Web-only 实机验收 |
| [DFlash Package Smoke](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52997773836) | 通过 | — |

## 历史排查记录（以下状态仅对应当时的提交）

记录时间：2026-12-31（UTC）
基线提交：`7e3d572`（`main`）
对应 CI：

- [Offline Package Smoke #52936893491](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52936893491)
- [DFlash Package Smoke #52936893582](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52936893582)
- [Real CPU Smoke #52936893430](https://github.com/haozhihuiYmh150/MyAI/actions/runs/52936893430)

### 当时的失败

### 1. Linux 一键启动 Web 失败后未观察到 CLI 回退

- 平台：Linux x64
- 工作流：Offline Package Smoke
- Job：`build package + one-click startup (MyAI-Linux-x64)`，`163893167264`
- 步骤：`Verify launcher web-first and CLI fallback`
- 结果：失败，耗时约 5 分 20 秒
- 现象：
  - 启动日志包含 `server_ready`、`backend=cpu`、`context_tokens=262144`
  - 随后出现 `web_ui_failed`
  - 测试等待 `ui_mode=cli` 超时
- 影响：Web 不可用时的一键启动回退路径未通过自动验证。
- 状态：已在 `934db98` 修复，待 CI 验证；`stop_web_ui` 增加有限等待和强制终止，避免 OpenCode web 不响应 TERM 时阻塞 CLI 回退。

### 2. Windows DFlash read smoke 中 OpenCode 异常退出

- 平台：Windows x64
- 工作流：DFlash Package Smoke
- Job：`build DFlash package + one-click startup (MyAI-Windows-x64-DFlash)`，`163893167456`
- 步骤：`Verify flat release and OpenCode read/rg smoke`
- 结果：失败
- 现象：
  - 模型服务启动正常，`backend=cpu`，`context_tokens=262144`
  - Agent read 测试运行约 37 分 38 秒
  - `agent_tool_result tool=read exit_code=-1073740791 elapsed_ms=2257577 json_events=0 tool_events=0 matched=False reason=exit_code_-1073740791`
  - 退出码 `-1073740791`（`0xC0000409`）
- 影响：Windows DFlash 的 Agent 工具调用稳定性仍存在问题。
- 状态：已在 `934db98` 为 CI 统一设置 `MYAI_CONTEXT=65536`，并让 `tests/real_smoke.py`、`tests/benchmark_agent.py` 读取该配置；待 CI 验证是否消除内存压力导致的异常退出。

### 3. Windows Real CPU 9B 推理速度异常并超时

- 平台：Windows x64
- 工作流：Real CPU Smoke
- Job：`llama.cpp + OpenCode 9B agent test (windows-2022)`，`163893166520`
- 步骤：`Check 9B inference and OpenCode read tool`
- 结果：失败，OpenCode message 测试超过 1200 秒
- 现象：
  - 基础模型生成速度约 6.38 token/s
  - OpenCode prompt 处理约 9.65 token/s（2641 token，273.6 秒）
  - OpenCode 生成阶段仅 0.11 token/s（22 token，185.6 秒）
  - 最终 `TimeoutError: OpenCode message timed out after 1200s`
- 影响：Windows CI 的 9B Agent 测试不稳定，耗时波动大。
- 状态：已在 `934db98` 为 CI 统一设置 `MYAI_CONTEXT=65536`，待 CI 验证速度和稳定性。

### 当时已验证的修复

- Linux Real CPU：上次 1200 秒超时，本次 5 分 44 秒通过；`tests/real_smoke.py` 已固定 `--title`。
- Linux Web API + UI：上次 UI 提交超时，本次 19 分 12 秒通过；`tests/web_smoke.py` 已等待 Agent/模型就绪并记录提交请求。
- CUDA Runtime 复用与 SHA256/指纹校验正常，Linux 打包保持约 2～3 分钟。

### 当时的待查项

### 4. 自动上下文可能接近 16 GB Runner 内存上限

- 现象：未设置 `MYAI_CONTEXT` 时，llama.cpp 自动选择 `n_ctx=262144`。
- 证据：DFlash Linux 实测峰值内存 14.62 GB / 总内存 15.61 GB（约 94%）。
- 风险：16 GB CI Runner 可能存在内存压力、Swap 或 OOM 风险。
- 说明：目前尚无 OOM / Swap 直接证据，不能认定 256K 是当前超时根因；`tests/real_smoke.py` 和 `tests/benchmark_agent.py` 自建 llama-server 命令，未读取 `MYAI_CONTEXT`。
- 状态：`934db98` 已将 CI 上下文限制为 65536，用户端仍保留自动上下文；后续结合内存监测和对照实验决定是否调整默认策略。

### 5. Web API 用例未验证工具调用链

- 现象：`web-smoke.json` 中三个 API 用例 `correct=true`，但 `tools=[]`。
- 原因：`tests/web_smoke.py` 目前只检查最终文本包含预期内容，不能证明实际调用了 read/grep 等工具。
- 状态：后续应从完整会话消息历史提取工具调用事件。

### 6. 已有资源门槛与 manifest 遗留问题

- Linux/Windows/macOS launcher 的 `CPU_MIN_DRAM` 优先级已修复为 `MYAI_CPU_MIN_DRAM_GB` 优先于 `MYAI_MIN_DRAM_GB`；CI 仍通过 `MYAI_MIN_DRAM_GB=8` 兼容 16 GB Runner。
- `packaging/manifest.json` 仍保留上游 Ubuntu 24.04 CUDA 资产与 `min_glibc: 2.38` 元数据；正式打包与 CI 通过本地归档覆盖，直接调用 `packaging/build.py` 未必使用自建 runtime。
- 状态：待统一和清理。
