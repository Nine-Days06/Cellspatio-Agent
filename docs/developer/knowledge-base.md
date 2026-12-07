# 知识库

[← 返回开发文档目录](README.md)

知识库复用 LightRAG，主库、方法库和 KG 记忆共用 PostgreSQL/pgvector 存储与同一个异步运行时。

## 组件

| 路径 | 职责 |
|---|---|
| `src/knowledge/lightrag_client.py` | LightRAG 封装、workspace、PG 四类存储 |
| `src/knowledge/async_runtime.py` | 进程级共享事件循环；所有 PG 后端 LightRAG 共用 |
| `src/knowledge/knowledge_index.py` | 覆盖索引；明确区分 `None`（无法确认）与空集 |
| `src/knowledge/knowledge_admin.py` | 运维状态、重排、pipeline 驱动 |
| `src/knowledge/qa.py` | 只读检索服务：chunk → 证据/来源、失败分类；不生成答案 |
| `src/knowledge/rerank.py` | 自动重排（配置后）：TEI 兼容 HTTP 打分、分批、候选上限与配置 |
| `src/knowledge/ollama_runtime.py` | Ollama 启停与空闲生命周期 |
| `src/knowledge/prompt_profile.py` | 领域实体类型与抽取规则注入 |

## 运行时边界

PG 后端 LightRAG 的连接池、事件循环和 workspace 是进程级共享资源。修改
`src/knowledge/async_runtime.py` 或 `src/knowledge/lightrag_client.py` 前，先核对
共享单例、稳定 workspace 和退出顺序；本机排障细节与历史实测保留在
`docs/agents/troubleshooting.md`（本地，不提交），本页只保留跨模块结论。

## Ollama 生命周期

模型存在性以服务端 `/api/tags` 为准；启停、自动下载、空闲关闭和预热由 `OLLAMA_*`
配置控制，具体键值和 `status()` / `start_mode()` 契约见
`src/knowledge/ollama_runtime.py` 与配置说明。

## 导入与问答

- 文献 ETL 导出后由 `src/knowledge/import_cli.py` 导入；批次名/列契约在
  `src/article_batches.py`。
- 导入前可运行 `build_pubtator_cache.py` 预计算基因 ID，避免重复 HTTP。
- `apply_domain_rules` 幂等注入实体类型与领域规则。
- 知识覆盖判断在 `src/control/kb_coverage.py`；自动补库默认关闭，仅
  `KB_AUTO_INGEST=1` 开启。
- 问答需要 Ollama embedding 与一个 LLM 供应商；只做受控单细胞 QC → marker 可以离线。

## 本地私有库与远程检索

桌面端默认使用本地 SQLite 库，不依赖 LightRAG/PG，也不把正文发往服务器：

| 路径 | 职责 |
|---|---|
| `src/knowledge/backend.py` | 检索接缝：`SearchRequest`、`SelectableKnowledgeSearchBackend`、local/remote/off/server 实现 |
| `src/knowledge/local_library.py` | 本地导入、切分、FTS 索引、三档检索、运行摘要、清空 |
| `src/knowledge/settings.py` | `local/remote/off` 设置；令牌只在进程内存，不落盘 |
| `src/knowledge/tokens.py` | 服务端只读令牌与进程内限速；CLI 见 `python -m src.cli.knowledge_tokens` |
| `src/api/routes_knowledge.py` | 桌面管理接口；`POST /api/knowledge/search` 只读检索 |

授权路径固定为 `search_knowledge` 工具；本地检索默认不混入运行摘要，用户显式
`include_run_memory=true` 或 `query_memory` 才查询运行记忆。远程请求体只含查询与
分页参数，不包含本地路径、文件名、正文或样本标识。桌面令牌由 Tauri
`save/load/clear_knowledge_token` 存入系统凭据库。服务端令牌只授予检索权限，
不能读取会话、项目或触发分析。

导入的 Markdown 若在首个片段以 `# 题名` 开头并紧随 `DOI:` 或 `PMID:` 等书目行，
证据与来源改用该题名，链接只由符合 DOI 编号格式的 DOI 或纯 ASCII 数字 PMID 构造；
正文、参考文献里的标识、四空格或 Tab 缩进的代码样例和任何 `URL:` 行都不作为身份。
题名含 Windows 盘符、UNC、POSIX 绝对路径或 `file://` 文件 URI 时回退导入文件名，
仍保留合格书目字段。
检索时只读取已选文档的首片，不改 SQLite 结构，旧库无需重新导入；没有书目头的资料
继续以导入文件名作为标题。

## 重排

- 默认不配置，未配置时检索零外部调用；配置 `KNOWLEDGE_RERANK_*` 后每轮自动重排，
  没有用户开关。参数见 `.env.example`。
- 只接受 TEI 兼容 `POST /rerank`：请求 `{"query","texts","model"}`，响应
  `[{"index","score"}]`。配置意味着查询与片段文本会发往该 endpoint。
- 重排只改变候选顺序，在来源去重、`survey` 多样性与 `exhaustive` 分页之前；
  超时、连接失败、格式异常或全部缺分整体回退原序；部分缺分只重排已打分片段，
  未打分片段留在原位。结果带 `rerank_status`，证据区据此显示已应用或回退原因，
  检索不因此失败。
- 分页游标绑定提供方与模型指纹；换模型后旧游标会被拒绝。

## 评测

文献证据链路的混合评测在 `evals/knowledge_tool_cases.jsonl`，入口为
`python -m evals.run_knowledge_tool_eval`，分三层：
`--scripted` 用脚本化 LLM + 假工作流只校验运行器与阈值；`--tools` 用真实模型 +
假工作流只报告工具选择与格式（`--live` 为弃用别名）；`--e2e` 使用真实模型、
真实 WorkflowManager 与真实检索，只跑 literature 用例（分析与
记忆类留在工具选择层），才支撑“不差于旧链路”的质量结论。端到端层若误用假工作流
会直接失败，不会静默降级。
`evals/run_eval.py` 按进程环境运行，默认校验 `search_knowledge` 工具路由；
它不会自动切换到 legacy，旧 `query_knowledge` 路由已不再是默认链路基线。
旧五阶段问答评测（`evals/run_qa_eval.py`）已随独立问答入口删除；回答质量统一由
上面的混合评测覆盖，评测不记录人工复核，也不自动判定回答正确性。

重排开/关的离线 A/B 在 `evals/knowledge_rerank_cases.jsonl`，入口
`python -m evals.run_knowledge_rerank_eval`：同一候选集分别跑重排关/开，输出
nDCG/MRR、命中率与来源数。离线层用人工 grade 当假打分器，只验证选择管线与指标，
不能替代真实提供方的质量结论；正式启用（配置 `KNOWLEDGE_RERANK_*`）前需用真实
endpoint 复测。
