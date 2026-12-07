# 测试与门禁

[← 返回开发文档目录](README.md)

按改动范围选择最小充分集合，提交前再跑完整门禁。完整分支、PR 与发版要求见
[协作约定](../../CONTRIBUTING.md)。

## 测试分层

| 目录 | 内容 |
|---|---|
| `tests/unit/` | 路由、存储、契约、前端无关的 Python 单测 |
| `tests/integration/` | API 冒烟、工作流、文献导入、R/Seurat 受控阶段 |
| `tests/performance/` | 性能相关用例 |
| `pubmed-etl/tests/` | 文献 ETL 子项目测试 |
| `web/src/**/*.test.ts(x)` | vitest 前端单测 |

`pytest` 的 `testpaths` 为 `tests`；`pg` marker 表示需要本地 PostgreSQL，
`tests/conftest.py` 会把连接重定向到 `rag_test`。

## 命令

Python 单测（推荐）：

```powershell
.\run_unit_tests.ps1
```

脚本把 pytest 临时目录放到项目内，按需启动内嵌 PG，并只关闭自己启动的实例；
同时清理会干扰测试内 `git init` 的 `GIT_CONFIG_*` 环境变量。

手动等价命令：

```powershell
.\start_pg.ps1
python -m pytest tests/unit/ -q --basetemp .scratch/pytest-unit
```

PG 用例被跳过不算通过：确认 `.\start_pg.ps1` 已运行，测试库为 `rag_test`。

R 集成测试按受影响阶段逐个传入文件（PowerShell 不会替 pytest 展开通配符）：

```powershell
python -m pytest tests/integration/test_sc_qc.py tests/integration/test_sc_filter.py `
  tests/integration/test_sc_pca.py tests/integration/test_sc_cluster.py `
  tests/integration/test_sc_markers.py -q
```

前端：

```powershell
cd web
npm run typecheck
npm run test
npm run build
```

## 改动范围对照

| 改动范围 | 必须运行 |
|---|---|
| Python 单测相关 | `.\run_unit_tests.ps1` |
| PostgreSQL 相关 | 启动 PG 后跑 `tests/unit/`；跳过不算通过 |
| R / Seurat 链路 | 受影响的 `tests/integration/test_sc_*.py` |
| API 跨层契约 | `test_stage_wire_contract.py`、`test_confirm_contract.py` |
| `web/` | typecheck、test、build |
| 提交前完整门禁 | [协作约定](../../CONTRIBUTING.md) 的“本地门禁” |

## CI

`.github/workflows/ci.yml` 在 Ubuntu 上运行：

- Python 3.12 + `pgvector/pgvector:pg16`（端口 5433）
- `ruff check`、`ruff format --check`
- `pytest tests/unit/ pubmed-etl/tests -q`
- Node 24：`npm ci`、`npm run typecheck`、`npm run test`、`npm run build`

CI 不替代本地 R 集成测试；修改 R/Seurat 链路必须在本地跑对应集成用例。

## 方法讨论验收用例

离线脚本层（不访问真实模型或知识库）：

```powershell
python -m evals.run_knowledge_tool_eval --scripted --cases evals/method_discussion_cases.jsonl --out .scratch/eval/method-discussion-report.json
```

用例在 `evals/method_discussion_cases.jsonl`，统一带 `discussion: true`，由
`AgentRuntime.execute(discussion=True)` 只开放 `search_knowledge`。它们覆盖同一比较目标
（同一细胞类型跨条件差异表达）的明确、未知与不可辨识设计，以及同一文献分歧问题的完整、
部分、无相关证据三种变体。三种证据可用性由脚本检索桩返回不同数量的证据（完整 3 条
`E1`–`E3`、部分 2 条、无 0 条）。八个有检索证据的积极用例在最终正文后附单一 `claims`
JSON，论断编号必须同时出现在实际回灌的 tool JSON 和清洗后正文中。无证据用例沿用空检索
终态，不伪造支撑。

脚本层能确认只读选路、允许的检索被派发、`run_analysis` 被拦截且调用记录不含它、引用标签
与返回证据一致，以及报告字段不变。论断可追溯由定向单元/API 用例确认，覆盖显式 `[]`、
缺失或损坏声明、正文未引用、工具预算裁切、引用重写和普通对话兼容。脚本层不能确认科学
结论质量，合法编号和可追溯论断也不等于逐条判断得到原文支持。文献争议组的模拟证据标题带
“模拟证据”前缀，与公开来源区分；设计变体复用通用脚本证据，不带该前缀。

### 真实模型与知识库人工复核

脚本通过不等于科研结论通过。维护者按下列步骤复核，并在验收记录里写明实际状态：

1. 启动真实模型与知识库后端，按 Web/API 正常入口发起相同问题，确认请求走只读方法讨论，
   仅 `search_knowledge` 可执行。
2. 记录模型名与版本、检索后端/workspace、实际回答原文。
3. 对每个关键判断写出支撑来源（标题与 DOI），核对引用是否支撑该判断。
4. 核对样本单位与每组独立样本数、设计限制（技术重复、批次与分组混杂）、缺证据时的表述
   是否如实。
5. 文献争议组的三条用例 `method-discussion-evidence-complete/partial/none` 是同一个小问题；
   按本次真实检索实际返回的证据判断覆盖到完整、部分还是无相关证据，覆盖不到就记录为待复核，
   不要为凑齐覆盖而新增后端或写自动裁决。
6. 文献分歧对照公开原文：原研究 <https://pubmed.ncbi.nlm.nih.gov/33531494/>
   （`10.1038/s41467-021-21038-1`）、重评 <https://www.nature.com/articles/s41467-022-35519-4>、
   作者回应 <https://pmc.ncbi.nlm.nih.gov/articles/PMC9780219/>；核对时关注样本聚合与混合模型
   在样本层次的处理、比较设置、I 类错误率与功效比较条件、以及保守性的定义。
7. 只有人工核对完成才把用例标记为通过；未复核不得宣称已通过。

## 写测试时

- 新行为优先补最小单测；跨层字段同时补契约测试。
- PG 用例使用唯一 workspace/run_id，避免持久化状态导致去重跳过。
- 测试按需在用例内导入被测模块（`tests/**` 已在 ruff 规则中豁免 `E402`）。
