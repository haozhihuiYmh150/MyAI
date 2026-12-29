# Local benchmark results

将 `tests/benchmark.py` 和 `tests/benchmark_agent.py` 在本机生成的 JSON 放在这里，然后运行：

```bash
python tests/render_local_benchmark.py
```

脚本会把结果自动填入根 `README.md` 的 `local-benchmark` 标记区间；如果有 `benchmarks/local/*.json`，GitHub Actions 也会在推送后自动更新 README，无需手工抄表。
