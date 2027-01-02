# 本地实测指标与测试分层

目标：在不拖慢日常启动的前提下，留出可比较的启动数据；真正的耗时、吞吐和资源峰值由独立脚本测量。CI 数据只用于版本回归，不能代表个人电脑体验。

## Ubuntu 测试机初始化：可选的桌面录屏环境

纯性能 benchmark 和自动评分 E2E 无需桌面。需要在 Ubuntu 22.04 x64 命令行机器上录制启动窗口和 Web 界面时，先按[录屏说明](e2e.md#web-演示录屏)准备 Chrome、Playwright 等前置依赖，再从仓库根目录执行：

```bash
bash tests/init_x11.sh
```

脚本按需将 Xvfb、Openbox、xdotool 和相关库解包到 `~/.local/share/myai-x11`。看到 `1600 900` 和 `X11 ready` 即表示自检通过。自检结束后虚拟桌面自动关闭；录制时把录制命令作为参数传给同一个脚本。

## 一、指标放在哪里测

### 1. 一键启动流程：只记录阶段时间，不做额外推理

普通启动只允许增加轻量计时和状态记录，不发送测试 Prompt，不在后台启动额外进程，不上传数据。

| 指标 | 怎么测 | 是否需要改启动器 | 用途 |
|---|---|---|---|
| `runtime_extract_ms` | 首次解压 runtime 开始到 `.ready` 完成；已有缓存时不产生 | 已有 | 首次与再次启动差异 |
| `server_ready_ms` | 启动 llama-server 到 `/health` 返回 ok | 已有 | 模型加载耗时 |
| `startup_to_opencode_ms` | 启动器入口到准备调用 OpenCode 前；包含首次解压、模型加载、配置文件和语法资源准备 | 需要补日志 | 用户真正等待的启动时间 |
| `backend` / `gpu_layers` | 实际成功启动的后端，GPU 失败回退 CPU 后也需记录正确 | 需要修正 | 区分 GPU 与 CPU 结果 |
| `threads` / `context_tokens` | 启动参数和 llama-server 实际返回 | 已有 | 解释速度差异 |
| `hardware.json` 基本信息 | CPU 逻辑核数、当前可用内存、GPU 空闲显存 | 已有，可补充 CPU 型号/总内存/显卡型号 | 复现实验环境 |

启动器不改动的指标：

- **TTFT、tokens/s、完整任务耗时**：需要主动向模型发请求，不能放在普通启动流程。
- **峰值内存/显存**：需要外部轮询采样，普通启动不常驻监控。
- **调用链任务正确率和耗时**：属于端到端 Agent 测试，单独运行。
- **OpenCode `read`/`grep` smoke**：继续留在 `MYAI_CHECK=agent` 诊断模式，不作为普通启动或性能指标。

### 2. 一键启动的诊断模式：只做正确性检查

`MYAI_CHECK=agent` 现有的 `opencode_read_ms`、`opencode_grep_ms` 可以保留，用来确认离线包能完成工具调用；任务很短，不代表真实调用链分析速度，不放进普通一键启动。

### 3. 独立测试：测速度、资源和任务质量

独立脚本需要明确控制冷/热、后端和重复次数：

| 测试 | 建议脚本 | 指标 |
|---|---|---|
| 冷启动/热启动 | 一键启动的 `launcher.log`（记录解压与启动阶段）；`tests/benchmark.py` 测服务重启 | `runtime_extract_ms`、`startup_to_opencode_ms`、`server_ready_ms`、峰值内存/显存 |
| 直接推理吞吐 | `tests/benchmark.py --backend cpu|gpu|auto --runs N` | `ttft_ms`、`total_ms`、`prompt_tokens`、`prompt_per_second`、`predicted_tokens`、`predicted_per_second`、峰值内存/显存 |
| 端到端 Agent 任务 | `tests/benchmark_agent.py --backend cpu|gpu|auto --runs N` | 任务总耗时、工具调用次数、是否答对、模型生成 token、峰值内存/显存 |
| GPU 回退/异常 | 独立 smoke | GPU 启动失败后是否成功回退 CPU，实际 `backend=cpu` |
| 稳定性/浸泡 | 独立脚本 | 连续多次启动、多个任务后的内存增长和失败率 |

## 二、作者机器上的测试矩阵

同一台 Ryzen 7 5700X（内存待确认）上，固定同一个包、模型和请求，分别测：

1. **纯 CPU**：不启用 CUDA，确认 `selection.json` 的 `backend=cpu`；记录 `threads`。
2. **CPU + RTX 3060**：确认实际启动为 `backend=cuda`；记录上下文长度、`gpu_layers`、显存峰值。

每种配置至少测：

- **冷启动**：删除 MyAI runtime 缓存后首次启动，记录解压和模型加载；严格冷启动应尽量在重启系统或释放文件缓存后测，并注明条件。
- **热启动**：保留 runtime 缓存再次启动，记录 `server_ready_ms` 和 `startup_to_opencode_ms`。
- **直接推理**：相同的短 Prompt，记录 TTFT、总耗时、prompt 和生成速度。
- **典型 Agent 任务**：使用固定的公开测试项目和固定 Prompt，至少包含：
  - 读取单个文件并返回内容；
  - 在测试项目中搜索唯一标记；
  - 分析一个固定的跨文件调用链，记录关键文件和函数。

每个数字至少重复 3 次，记录单次值并取中位数；同时记录任务是否答对。答错的快结果不算通过。

## 三、建议的数据格式

测试结果使用 JSON 保存，便于 README 表格和 CI 回归比较。示例字段：

```json
{
  "schema": 1,
  "timestamp": "",
  "commit": "",
  "package": "",
  "os": "",
  "cpu_model": "",
  "logical_cores": 0,
  "ram_total_gb": 0,
  "ram_peak_gb": 0,
  "gpu_model": "",
  "vram_total_gb": 0,
  "vram_peak_gb": 0,
  "backend": "cpu",
  "threads": 0,
  "context_tokens": 0,
  "cold": true,
  "run": 1,
  "runtime_extract_ms": null,
  "server_ready_ms": null,
  "startup_to_opencode_ms": null,
  "direct": {
    "ttft_ms": null,
    "total_ms": null,
    "prompt_tokens": null,
    "prompt_per_second": null,
    "predicted_tokens": null,
    "predicted_per_second": null
  },
  "agent": {
    "task": "",
    "wall_ms": null,
    "tool_calls": null,
    "correct": null
  }
}
```

`runtime_extract_ms` 在热启动没有解压时写 `null`，不要写成 `0` 或重复累加。

## 四、实施顺序

1. 启动器已补充 `startup_to_opencode_ms`，并在 GPU 启动失败回退 CPU 后重写 `selection.json` 的实际后端记录（Linux/Windows/macOS 启动器同步修改）。
2. `tests/benchmark.py` 已支持 `--backend cpu|gpu|auto`、`--runs`、线程数、峰值内存/显存采样和机器信息。
3. 已新增 `tests/benchmark_agent.py`，使用固定的小型调用链测试项目和三类任务（read、grep、callchain）记录耗时、工具调用、token 与正确性。
4. 仍需在你的 5700X + RTX 3060 机器上运行纯 CPU 与 GPU 对照；结果 JSON 放入 `benchmarks/local/` 后，`tests/render_local_benchmark.py` 会自动写入 README，推送 JSON 后 `Update local benchmark README` workflow 也会自动更新，不需要手工抄表。

## 六、在本机生成产出

```bash
# 纯 CPU 直接推理，建议 3 次取中位数
python tests/benchmark.py --package extracted --backend cpu --runs 3 --threads 8 \
  --output benchmarks/local/5700x-cpu.json

# RTX 3060 直接推理
python tests/benchmark.py --package extracted --backend gpu --runs 3 --threads 8 \
  --output benchmarks/local/5700x-gpu.json

# Agent 端到端任务
python tests/benchmark_agent.py --package extracted --backend cpu --runs 1 --threads 8 \
  --output benchmarks/local/5700x-agent-cpu.json
python tests/benchmark_agent.py --package extracted --backend gpu --runs 1 --threads 8 \
  --output benchmarks/local/5700x-agent-gpu.json

# 生成 README 里的实测区块
python tests/render_local_benchmark.py
```

如果发布包已经运行过，runtime 目录可通过 `--runtime-dir` 指定；命令中的 `extracted` 替换为你的发布包目录即可。

## 五、隐私边界

测试只记录耗时、硬件、配置和任务是否完成；不把 Prompt、模型完整回答、项目源码或私有路径写入发布数据。首次发布实测使用公开项目或 MyAI 自身源码作为固定测试集。
