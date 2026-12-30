# KV Cache 卸载、显存预算与预取设想

记录时间：2026-12-29

本文记录 MyAI 对 KV Cache 分层/卸载的调研结论、llama.cpp 当前能力边界、3060 12GB 的量化预算，以及后续可尝试的设想。详细评测数字在实测后补充；不要把本文的估算当成已测结果。

## 1. 当前 llama.cpp CUDA 的行为

结论：当前主线 llama.cpp（本地 1.2.0 / `b11418` 打包二进制也一致）没有 MFlashKV 式的“计算 layer N/N+1 时异步预取 layer N+2 KV 到 GPU”机制。

- **按 layer 静态放置 KV**：`llama-kv-cache.cpp` 按每个 layer 所在 backend 分配 K/V buffer。`--kv-offload` 开启时，GPU offload 层 KV 在显存，CPU 层 KV 在 host DRAM；`-nkvo / --no-kv-offload` 时 KV 全在 CPU DRAM。
- **没有动态分层/迁移**：`-nkvo` 会把 KV store 到 attention 输出之间的计算强制放回 CPU（`llama-graph.cpp`），属于“CPU attention + per-layer 数据搬运”，不是 GPU 异步预取。
- **scheduler 只按依赖搬运**：跨 backend copy 在生产者/消费者边界按拓扑顺序触发，没有 KV block 预测、page table、双缓冲、预取队列或独立 I/O kernel。
- **MSA 支持不等于 MFlashKV**：较新的 llama.cpp 有 `llama_kv_cache_msa` / MSA indexer 相关代码，但 KV 仍整体放在 backend buffer；没有 SSD/DRAM KV 分层，也没有 lookahead block 预取。
- 代码里存在的部分 `prefetch` 是 DeepSeek/HY 等模型的 **per-layer token embedding 预取**，不是 KV cache 预取。

## 2. MFlashKV / MSA2 参考

来源：MiniMax-M4 技术报告（arXiv:2612.11484，第 21–22 页）、[MiniMax-AI/MFlashKV](https://github.com/MiniMax-AI/MFlashKV)、[MiniMax-AI/MSA](https://github.com/MiniMax-AI/MSA)。

- MSA2 的 two-layer lookahead indexer 在 layer `n-2` 就为 layer `n` 选择 KV block。
- MFlashKV 用这些选择做 cache planning：去重、查 HBM 命中、预留 HBM 槽位，再用 GPU-driven I/O 的 submission/completion kernels 异步读 NVMe，把读盘和中间层计算重叠。
- 这是**模型–存储协同设计**：需要稀疏 attention 的 lookahead indexer 和配套 runtime，不是给任意 dense 模型加权重就能复现。真正消费 KV 的 attention 仍要等所选 block 就绪，晚到只会产生等待，不改变选择结果。
- 关键前提是**稀疏访问**：每层只取少量被选中的 block。对 dense full attention，每个 token 都要读完整 KV，PCIe/DRAM 搬运量远大于 MFlashKV 的工作集，不能直接照搬。

## 3. HF 上的小型适配案例

- `saladday1/Qwen4-35B-A3B-MFlashKV`（2026-12-24 发布，社区实验适配）
  - 基于 `RadixArk/Qwen4-35B-A3B-NVFP4`，35B total / 3B active MoE。
  - 发布约 65 MiB 的 Index 权重 checkpoint（68,160,040 bytes，更新 10,485,760 个参数），只改 10 个 sparse attention indexer 的 query 行，不是完整重训。
  - 实现是 `L-3`：比 M4 报告的 `n-2` 再提前一层，从三层前的前 FFN 状态预测 indexer query；配合自定义 SGLang/MFlashKV runtime 预取 NVMe KV page。
  - 硬件要求：Linux、RTX 5090 32GB、约 20GiB host RAM、独立未挂载 NVMe 分区；不是 `transformers` 开箱模型。
- HF 上搜索 `MiniMax-M4` 出现的 1B 蒸馏/benchmark 模型（如 `RoosterGroup/MiniMax-M4-Distill-MiniCPM-V-4.7-1B-test`、`PreTrainBench/minimax-m4-seed*`）均**没有使用 MSA2/MFlashKV**。
- 社区相关实现/移植（非 HF 完整模型）：`lftxd1/MFlashKV-UVA`、`ymiletsgo-design/RustingStrata-MFlashKV-1M-Looped`、`paperMoose/mflashkv-repro`、`akz-6/mflashkv-local`。

结论：HF 上目前没有 1B–9B 级别原生使用 MFlashKV 的模型；最小可用案例是 35B-A3B，而且依赖特定 sparse attention 结构、单卡大显存和 NVMe runtime。

## 4. 3060 12GB + Ornith-9B 的显存预算

模型元数据（实际 GGUF 读取）：

- `qwen35`，32 层主干 + 1 个 MTP 层；`full_attention_interval=4`，主干只有 8 个 full-attention 层，其余 24 层是线性注意力（gated delta net），状态开销很小。
- 4 KV heads，K/V head dim 256，`q8_0` KV。
- 主干 KV：每 token 约 17 KiB，256K 约 **4.25 GiB（4352 MiB）**；128K 约 **2.125 GiB（2176 MiB）**。
- MTP draft 若也按 256K 分配 1 层 full-attention KV，再加约 **0.53 GiB（544 MiB）**；128K 时约 0.27 GiB（272 MiB）。
- 模型权重：GGUF 文件约 **5.38 GiB**（5,780,090,816 bytes）。

估算（3060 12GB 实际可用约 11–11.5 GiB，视桌面/驱动占用）：

| 配置 | 权重 | KV | 其他（CUDA/计算图） | 合计 | 3060 12GB |
|---|---:|---:|---:|---:|---|
| 256K + MTP | 5.38 GiB | 4.25 + 0.53 GiB | ~1–2 GiB | ~11.2–12.2 GiB | 放不下/非常贴边，通常需 CPU offload 降层 |
| 128K + MTP | 5.38 GiB | 2.13 + 0.27 GiB | ~1–2 GiB | ~8.8–9.8 GiB | 比较稳妥 |

启动器默认不写死 `-c`，而是让 `llama.cpp --fit` 按实际可用显存/内存和模型自身的 `n_ctx_train` 上限选择上下文；模型上限由 GGUF 元数据动态读取，并通过 `MYAI_CONTEXT` 支持显式覆盖（会被模型上限截断）。构建包时还会把模型上限写入 `runtime.env` 的 `MYAI_MODEL_CONTEXT` 作为无 Python 时的回退值。因此 3060 12GB 会自然落到接近 128K 的可用档，更高显存档则可以自动使用模型完整上下文。

注意：以上是静态容量估算，尚未在真实 3060 12GB 上测启动、吞吐和 CUDA 峰值；需要真机验证后再写入 README/发布说明。

## 5. 后续设想

1. **先做确定性降档**：已默认交给 `llama.cpp --fit` 按实际可用显存/内存和模型上限选择上下文，并保留 `MYAI_CONTEXT` 覆盖；同时评估 KV 量化（`q8_0` 已使用，进一步 `q4` 需验证质量和后端支持）。
2. **测 CPU KV 模式的真实代价**：对比 `-nkvo`、部分 `-ngl`、纯 CPU 的启动成功率和 decode tok/s；这类模式只是把 KV/attention 放 CPU，不是预取，不能期待 MFlashKV 收益。
3. **Dense 模型的有限预取**：若坚持 CPU DRAM ↔ GPU 分层，需要给 llama.cpp 增加 paged KV + pinned host buffer + 双缓冲，在 layer N/N+1 计算期间对 layer N+2 做异步 H2D copy，并在 attention 前 event 同步。对 dense full attention，256K 每层 KV 数百 MiB，单 token decode 的搬运量会压垮 PCIe，因此只适合较短上下文/部分层，或配合稀疏/压缩 KV。
4. **真正想复现 MFlashKV**：需要换到带 lookahead indexer 的 sparse attention 模型（如 MSA2 系）并改 llama.cpp/独立 runtime 做 block selection、HBM 槽位管理、异步 NVMe/DRAM I/O；不建议在本代 dense 9B 上强行实现。
5. **与 DFlash 区分**：DFlash 是 speculative decoding 的 draft/feature 加速，不解决 KV 容量问题；长上下文容量仍由上下文上限、KV 量化、分层/卸载和模型结构决定。

## 相关文件

- `docs/research.md`：整体调研与邻近项目
- `docs/strata-relic.md`：Strata 的 VRAM/RAM/SSD 分层与 DFlash2 记录
- `docs/models.md`：模型候选和 3060 上下文建议
- `docs/packaging.md`：启动器显存/内存检查和 fit 行为
