# 模型候选与评测

My AI 运行时只固定一个模型。本文件用于记录候选模型、评测结果和最终选择依据，避免把具体模型信息塞进 README 或调研报告。

## 选择原则

候选模型必须同时满足：

- 许可证允许随离线包再分发
- 支持 tool calling，适合 Agent 工作流
- 能通过 OpenCode + llama.cpp 稳定运行
- 7B/8B/9B Q4 级别可在 12GB 显存和普通内存机器上兜底
- 中文文档摘要、抽取、问答可用
- 量化后有合理的上下文余量，不会一加载就 OOM
- 模型发布来源和许可证清晰，最好有固定版本和校验和

## 当前候选

### 1. Ornith-1.0-9B-GGUF

- 链接：https://huggingface.co/ornith-ai/Ornith-1.0-9B-GGUF
- 同源仓库：https://huggingface.co/deepreinforce-ai/Ornith-1.0-9B-GGUF
- 定位：9B dense，agentic coding，reasoning model
- 许可证：MIT（发布前核对实际 LICENSE 和基础模型许可证）
- 状态：**重点候选，待实测**
- 已知信息：
  - 输出默认带 `<think>...</think>`
  - 模型卡提供 llama.cpp / Ollama / vLLM / OpenAI-compatible 接入示例
  - 厂商自测 Terminal-Bench 2.1 43.1、SWE-bench Verified 69.4，需独立复测
  - 以 `ornith-ai` 和 `deepreinforce-ai` 两个名称出现，发布前确认来源关系

GGUF 体积：

| 量化 | 大小 |
|---|---:|
| Q4_K_M | 5.63 GB |
| Q5_K_M | 6.47 GB |
| Q6_K | 7.36 GB |
| Q8_0 | 9.53 GB |
| BF16 | 17.9 GB |

初步适配判断：

- 3060 12GB：优先 Q4_K_M，上下文建议从 16K～32K 起步测试；当前 9B 混合注意力 + q8_0 KV 下，128K 约 2.1 GiB KV，较稳妥的实际上限需真机确认（见 `docs/kv-cache.md`）
- 5090 32GB：可测试 Q5/Q8 和更长上下文
- CPU：只适合慢速兜底，需要实测可接受性
- 需要重点验证：llama.cpp chat template、tool calling、reasoning 输出处理、中文文档任务

风险：

- 基准为模型方自测
- 128K/256K 上下文是评测配置，不代表 12GB 显存可直接使用
- reasoning 会增加输出 token 和等待时间
- 模型来源和许可证需进一步确认

### 2. 其他待调研候选

以下是 Hugging Face 上观察到的方向，尚未完成模型卡、许可证和实测审查：

| 方向 | 候选 | 适用档位 | 状态 |
|---|---|---|---|
| Qwen Coder 系列 | `Qwen3-Coder-30B-A3B-Instruct-GGUF` 等 | 24GB+，高配包 | 待调研 |
| Qwen 通用系列 | Qwen3.5/3.8 9B、27B 量化模型 | 标准/高配包 | 待调研 |
| Gemma Coder/多模态系列 | Gemma 4 12B、26B-A4B 等 GGUF | 标准/高配包 | 待调研 |
| 更小的 CPU 兜底模型 | 4B～8B coding/agent 模型 | CPU/低内存包 | 待调研 |
| Ornith 新版本 | `ornith-ai/Ornith-1.5-9B-GGUF` 等 | 标准包 | 待确认来源和许可证 |

## 评测矩阵

每个进入最终候选的模型至少在以下维度记录结果：

| 维度 | 测试内容 |
|---|---|
| 启动 | llama-server 加载时间、显存/内存峰值、失败回退 |
| 工具调用 | 文件读取、Shell、写入、多步骤任务成功率 |
| 代码任务 | 小仓库理解、定位 bug、修改验证 |
| 文档任务 | 中文摘要、字段抽取、长文档问答、表格/PDF 文本 |
| 长上下文 | 16K / 32K / 64K 稳定性与速度 |
| 输出质量 | 幻觉、拒答、结构化输出、格式遵守 |
| 性能 | Prefill 速度、Decode tokens/s、CPU 兜底速度 |
| 稳定性 | 多次启动、退出清理、端口冲突、断网运行 |
| 许可证 | 是否允许再分发，是否需要附带 NOTICE |

## 当前决策

- 第一版候选池优先测试 `Ornith-1.0-9B-GGUF` 的 Q4_K_M。
- 如果它满足工具调用和文档任务要求，可作为 9B 标准包默认模型。
- 如果工具调用或中文文档效果不稳定，再回退到 Qwen Coder 或 Gemma Coder 方向。
- 没有实测通过前，不把任何模型写死为“默认模型”。

## 更新规则

新增候选模型时，至少补充：

1. 模型链接、发布者、许可证
2. 参数规模、量化文件大小
3. 是否支持 tool calling / reasoning
4. 目标硬件档位
5. 评测结果和失败案例
6. 最终状态：候选 / 淘汰 / 已选
