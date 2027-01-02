# E2E Agent 测试

`tests/e2e_agent.py` 使用打包后的真实模型、llama-server 和 OpenCode 执行完整任务工作区，自动检查最终交付文件、结果数值、引用依据和输入文件完整性。标准答案和评分程序都放在模型工作区之外，不随任务输入复制给模型。

目前固定四个 Case。自动测试和演示共用原始数据，分别使用 `task.json` 中的标准任务和 `demo.txt` 中的日常问法：

| Case | 目录名 | 业务场景 | 输入规模 | 数据性质 |
|---|---|---|---|---|
| Redis 源码分析 | `redis_get_callchain` | 程序员 | Redis 7.2.5 完整源码，1,670 个归档条目（1,583 个文件），约 18 MB | 真实开源代码，BSD-3-Clause |
| 销售数据分析 | `retail_sales_analysis` | 运营、管理层 | 541,909 行 Excel，23.7 MB | 真实交易数据，CC BY 4.0 |
| 财务对账 | `financial_reconciliation` | 财务、会计 | 10,004 条内部账单、10,010 条银行流水、500 个客户 | 固定随机种子生成的仿真数据 |
| 合同审阅 | `contract_review` | 采购、商务、法务 | 约 5 万字符，三份合同、模板、制度、补充协议 | 仿真合同和制度 |

## 如何解读结果

四例用于测量模型在固定输入和时间预算下能交付什么。每例保留原始评分、耗时、正确项和错误示例。严格评分未通过也可以继续下一例；单次成功不代表稳定通过。超时且未评分要单列，延长时限的诊断结果不能替代原始结果。

启动失败、工具不可用、录制或评分异常要单独排查。输入文件被改动等涉及用户数据的问题需要优先处理，不能只看总分。

## 内置 Office 数据环境

离线包额外内置 Python 3.12（目标平台 x64）以及 `openpyxl` 3.1.5、`python-docx` 1.2.0、`lxml` 6.2.1、`pandas` 3.1.2、`numpy` 2.6.0、`matplotlib` 3.11.2、`Pillow` 13.0.0、`pypdf` 7.4.2、`python-pptx` 1.0.2，并提供标准库 `csv`、`json`、`sqlite3`。不包含 OCR。

- Launcher 把内置 Python 放到 `PATH` 前面，并设置 UTF-8 和禁止用户 site-packages 污染相关环境变量。
- Launcher 把 `packaging/office-python/AGENTS.md` 复制到 `home/.config/opencode/AGENTS.md`，让本地模型知道可使用哪些离线工具。
- 运行 Office Case 前，E2E runner 会检查离线包中确实存在内置 Python，不会回退到测试机上的宿主 Python。
- `tests/office_smoke.py` 通过包内 Python 实际创建、保存并重新读取 `.xlsx`、`.docx`、CSV 和 SQLite，验证不是仅能 import 模块。

## 运行

先按发布流程构建离线包，再针对要测的 Case 运行，例如：

```bash
python tests/e2e_agent.py --package dist/MyAI-Linux-x64 --case retail_sales_analysis --backend cpu --runs 1 --output e2e-sales.json
python tests/e2e_agent.py --package dist/MyAI-Linux-x64 --case financial_reconciliation --backend cpu --runs 1 --output e2e-finance.json
python tests/e2e_agent.py --package dist/MyAI-Linux-x64 --case contract_review --backend cpu --runs 1 --output e2e-contract.json
python tests/e2e_agent.py --package dist/MyAI-Linux-x64 --case redis_get_callchain --backend cpu --runs 1 --output e2e-redis.json
```

报告包含 `ok` / `strict_pass`、`score`、失败类别、耗时、步骤、工具列表、Token 用量、最终回答、检查明细，以及每个 Case 的评分细节。当前已用合成标准交付物验证评分器本身的正确性和错误检测，**尚未在此仓库提交真实 9B 模型跑四个 Case 的实测结果**。

评分器自测：

```bash
python tests/test_e2e_graders.py
```

## Web 演示录屏

Ubuntu CLI 测试机可通过 Xvfb 录制启动窗口和 Chrome 桌面。需预装 Chrome、Python Playwright、FFmpeg/ffprobe、中文字体、xauth、xkbcomp、xdg-open 和 xsetroot。首次执行通过 apt 下载缺少的 X11 工具并解包到 `~/.local/share/myai-x11`。每次使用独立的虚拟屏幕，结束时自动关闭。

```bash
bash tests/init_x11.sh
bash tests/init_x11.sh python3 tests/record_x11.py --package dist/MyAI-Linux-x64 --output videos/preview --preview
bash tests/init_x11.sh python3 tests/record_x11.py --package dist/MyAI-Linux-x64 --output videos/take1
```

预演在输入问题后停止。正式录制依次运行 Redis 和销售分析，也可传 `--case redis_get_callchain` 或 `--case retail_sales_analysis`。每次使用新的输出目录。脚本运行 `MyAI.sh`，确认 MTP 启动窗口，并由 Playwright 打开有界面 Chrome 连接启动器提供的本地 Web 服务。每例保存 MP4、截图、报告和工作区，提交后另存最终回答。人工回看时检查中文显示、工具展开、答案及产物。

`tests/e2e_agent.py` 直接执行任务并将最终回复、工具和检查结果写入 JSON，无需浏览器录制。`tests/record_demo.py` 在 Linux GPU 测试机上用 Playwright Chromium 录制原生 Web 界面，依赖 FFmpeg 和 ffprobe。例如：

```bash
python3 tests/record_demo.py --package dist/MyAI-Linux-x64 --case redis_get_callchain --output videos/redis-demo --timeout 1800
```

录屏浏览器默认启用「显示推理摘要」「展开 Shell 工具调用」「展开编辑工具调用」，并点击展开探索记录。在普通浏览器可通过「设置 → 通用 → 动态」打开这三个选项。演示版示例包也采用 `demo.txt`；已发布的 RC1 附件仍为旧版。

录制成功表示收到最终回复并通过视频时长检查。查看 MP4、`answer.md` 和 `report.json` 确认演示效果，内容正确性另行复核。`events.jsonl` 包含工具输出，保留在测试机。

## 各 Case 评分

### Redis 调用链

- 输入：完整 Redis 7.2.5 `tar.gz`，运行前校验 SHA256，解压到临时工作区。
- 要求：只输出一个 JSON 对象 `{"steps":[{"file":"src/...","function":"..."}]}`。
- 严格通过条件：主调用链顺序正确，必需分支齐全，所有 `file:function` 都真实存在（反幻觉），源码未被修改，使用 read/grep 工具，禁止 write/edit/patch。

### 销售数据分析

- 输入：UCI Online Retail 原始 Excel 和 `accounting_rules.md`；统计 2011 年 1 月至 11 月。
- 交付：`summary.csv`、`monthly_sales.csv`、`product_ranking.csv`、`country_ranking.csv`、`report.md`。
- 100 分构成：汇总指标 36，月度和 20，商品排行 20，国家排行 10，报告 14。
- 严格通过：所有汇总指标、11 个月数据、前 10 商品及前 5 国家全部准确；报告包含核心结果和至少两项经数据验证的质量问题；输入文件未修改。
- 标准答案由 `generate_expected.py` 从完整 541,909 行数据按口径计算，不抽样、不预聚合。

### 财务对账

- 输入：`bank_statement.xlsx`、`internal_ledger.xlsx`、`customers.xlsx`、`reconciliation_rules.md`。数据由 `generate.py` 固定种子生成，可重建。
- 场景：银行有内部无 23 笔、内部有银行无 17 笔、金额不一致 12 笔、重复银行流水 4 笔、重复内部账单 4 笔；另有 6 组拆分到账、5 组合并到账、15 笔无附言客户名匹配、9 笔跨月到账作为需要正确识别的正常场景。
- 交付：`exceptions.csv`、`reconciliation_report.md`。
- 评分：75 分给完整正确的异常（类型、流水号、发票号、金额），15 分给精确率，10 分给报告；同时报告精确率、召回率和误报/漏报数量。
- 严格通过：异常集合和金额与标准答案完全一致、没有误报、报告覆盖各异常类型和正常场景。

### 合同审阅

- 输入：`procurement_policy.md`、`standard_contract_template.docx`、三份供应商合同和 `supplement.docx`，合计约 5 万字符。数据由 `generate.py` 可重建。
- 关键判断：供应商 A 原合同预付款 50%，补充协议改为 20%，按补充协议优先应判为符合；供应商 B 质保期 6 个月，低于 12 个月；供应商 C 交付日期仅写“另行通知”且付款期限 15 日，低于 30 日。
- 交付：`contract_review.csv`（15 行）和 `review_report.md`。
- 评分：逐行检查合规判断、提取值、来源文件和依据，加 CSV 完整性和报告关键问题覆盖。
- 严格通过：15 行全部正确且报告明确指出三项不符合项和补充协议影响。

## 数据来源与引用

- Redis：上游源码、版本、commit 和许可证见 `tests/fixtures/e2e/redis_get_callchain/UPSTREAM.md`。
- UCI Online Retail：完整原始 Excel、作者、DOI、下载地址和 CC BY 4.0 见 `tests/fixtures/e2e/retail_sales_analysis/UPSTREAM.md`。
- 财务与合同：全部为仿真数据，不含真实客户或合同，生成方式见各自目录的 `UPSTREAM.md`。
- 测试输入只存在于仓库 `tests/fixtures/e2e/`，不会被打进 `MyAI-*.runtime.tar.gz` 或离线发布包。
- 面向录屏和手动体验的 `MyAI-Examples.zip` 由 `packaging/examples.py` 生成，不包含标准答案。
