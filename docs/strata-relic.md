# strata-relic 研究记录

记录时间：2026-12-28

项目：https://github.com/KyokoTanaami/strata-relic

## 是什么

`strata-relic` 是 [Niko1221/Strata](https://github.com/Niko1221/Strata) 的自定义 CUDA 分支/补丁，目标是让 Qwen4-35B-A3B 在 12GB RTX 3060（以及低内存机器）上高吞吐运行。MIT 许可，提供 Windows 预编译 ZIP 和 Linux 源码构建。

README 宣称的主要结果：

- RTX 3060 12GB：pooled decode 约 160.8 tok/s，相对 stock 版本约 +57%
- 支持 512K 上下文
- 使用 DFlash2 时接受率/吞吐继续提升；Universal DFlash2 drafter 可在单张 H100 上约 43 分钟训练完成

## 值得关注的技术

### 1. VRAM / RAM / SATA SSD 分层

Strata 把 MoE expert、Engram 查表等大表按可用显存放到 VRAM，其余放 RAM 或普通 SATA SSD：

- 通过异步直接 I/O（Windows `FILE_FLAG_NO_BUFFERING` + overlapped I/O）从 SSD 读缺失行
- 复用 in-flight 读请求，支持预取和整 head 加载
- VRAM 里保留热 expert/缓存，RAM 里可保留 expert 副本或部分 Engram head
- 在 Windows 上同时检查物理可用内存和 commit 限额（`MEMORYSTATUSEX`），避免只看空闲内存导致提交失败

对 MyAI 的 dense 9B 模型来说，expert/Engram 分层暂时不适用；但“VRAM 不足时降级/部分 offload”和“大文件按需读取”思路值得参考。

### 2. DFlash2 草稿与树验证

- block/tree speculative decoding：一次 draft 多个 token，按候选树交给 target 验证
- 候选 selector/top-k 表负责草稿分支选择
- 用紧凑词表索引覆盖常见 token，同时保留完整 BF16 表在 host memory，降低 GPU 侧查表成本
- DFlash2 append-only 索引可加入最近最多 1024 个 token 到草稿词表

当前 MyAI 的 `llama.cpp b11418` 只支持 `draft-dflash` / `draft-dspark`；本地较新的 `llama.cpp` 已包含 `draft-dflash2`。如果 DFlash 实验收益不错，下一步可以升级 llama.cpp 并评估 DFlash2。

### 3. 重复文本快速复制（suffix copy）

- 发现当前上下文已有匹配 suffix 时，先让 DFlash2 确认 1～2 个前导 token
- 一旦确认，后续最多 64 token 的复制窗口不再重复 draft，只做 target 验证
- 对代码重复、长文档拼接、agent 反复读写同一段上下文可能很有用

这个思路可以独立于 DFlash2，在 llama.cpp/MyAI 层做实验，但需要改动 speculative loop，风险较高。

### 4. 精确数学与低精度 kernel

- 编译时禁用 fast-math，保持目标模型的数值一致性
- IQ3_S AVX2 exact kernel 保证累加顺序与参考实现一致
- CUDA 侧针对 Q8_0 小矩阵、fused hyper-connection down projection 等做专用 kernel
- 用 exact benchmark 和长上下文 recall 验证，而不仅看 tok/s

## 对 MyAI 的结论

- **不直接迁移代码**：Strata 是独立推理引擎，不是 llama.cpp；其 MoE/Engram/SSD 分层对 dense 9B 价值有限
- **优先关注 DFlash2 / suffix copy / 低显存分层**：等当前 DFlash（b11418 + Ornith 1.5 DFlash Q4_K_M）CI 和实测结果出来后再决定
- **保留记录**：后续排查推理性能或设计低内存 GPU/CPU 混合路径时回看
