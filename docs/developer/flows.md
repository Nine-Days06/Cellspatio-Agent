# 关键流程

[← 返回开发文档目录](README.md)

本页记录跨层调用链和不能随意破坏的顺序/绑定关系。单模块细节见[模块地图](modules.md)。

## 对话与动态分析

```text
POST /api/chat（SSE）
  → chat_service.run_turn
  → AgentRuntime.execute（tool-calling，失败回退 IntentParser）
  → WorkflowManager 分发
  → run_analysis：_skill_plan → ModalRouter.read_analysis_plan
  → R 脚本生成 → 确认卡（SSE confirm_card）
  → /api/confirm → confirm_flow（script_confirm / script_cancel / data_confirm）
  → Rscript 执行 → 结果、空间图、修复脚本登记回原 run
  → WorkflowRecorder / WRROC / provenance（复现时才用 SnapshotManager）
  → SSE delta / tool_status / confirm_card / chart / done
  → web/src/lib/sse.ts → web/src/store/chat.ts
```

约束：

- `delta` 可带 `source=reasoning`，表示模型自述的思考增量；前端单独展示，
  不进入正文草稿、上下文、证据或导出。供应商常见字段为 `reasoning_content`
  或 `reasoning`，缺失时安静降级。
- 思考条与正式回答共用同一轮状态：正文开始后自动收起，结束后显示耗时；
  下一轮、切会话或失败且无正文时清空。多轮工具调用之间用空行分隔思考。
- 正文流式按轮判定：普通对话逐 chunk 下发；本轮真正调用了 `search_knowledge`
  之后才切换为整段缓冲，等工具结果回来再一次性下发。思考与工具状态不受影响。
- 无工具调用时走 `general_response`。
- 非单细胞分析与运行记忆是**非终态**：`run_analysis`（`analysis_type != single_cell`）
  和 `query_memory` 返回 `continue_tool_loop`，模型可继续检索或收口；分析产物
  （`results` 除 `knowledge_evidence` 外，以及顶层 `capsule_dir`/`run_id`）并入
  最终 `results`，与证据包一起落库。
- `search_knowledge` 默认启用，只读：检索证据（E 编号/来源）供模型继续推理，不生成答案、不写运行记录。
  `AGENT_KNOWLEDGE_TOOL` 设为 `legacy`（或 `off`/`false` 等停用值）会回退到旧 `query_knowledge`：
  由 LightRAG 直接作答并写运行记录，仅作兼容期排障，不再新增能力。
  `query_knowledge` 已弃用，只保留一个版本供回退；删除条件：一个发布版本内经日志/用户反馈确认无 legacy 使用，按 BREAKING 流程发布。
  用过检索的轮次必须引用真实 `[E#]`；服务不可用、没有证据、引用校验失败分别
  返回 `knowledge_unavailable` / `insufficient_evidence` / `citation_invalid`；
  显式关闭与未装配分别返回 `knowledge_disabled` / `knowledge_unconfigured`。
  方法讨论只在 `evidence` 非空时启用严格的论断校验：`claims` 必须是顶层、独立、闭合
  且位于回答末尾的单一 JSON 围栏，`text` 必须是字符串，`evidence_ids` 必须是数组。
  每个支撑编号都要同时出现在实际回灌的 tool JSON 与 Markdown 可见正文。四反引号外层
  代码块中的示例和正文行内的字面围栏标记不算声明，链接定义标题中的编号不算可见引用。
  显式 `[]`、缺失、损坏、多个围栏或没有可追溯论断都收口为 `insufficient_evidence`。
  正文编号合法但声明损坏时直接判证据不足。正文缺号或越界时先照常执行一次引用重写，
  坏声明不取消该重写。重写显式 `[]` 仍判证据不足，重写仍缺号或越界则返回
  `citation_invalid`。普通对话与 `sources_only` 不启用在正文引用之外的额外门槛。
  证据包随助手消息存于 `results.knowledge_evidence` 供刷新后展开，保存完整正文；
  `answer` 回灌完整正文；`survey`/`exhaustive` 保留节选上限。回灌模型只保留 `E#`、
  标题、年份与来源关系；超过单次上限时按整条证据删减并显式报告省略数，正文本身不截断，
  也不返回截断的 JSON 前缀。证据包同时带 `scope`、`evidence_count`、`source_count`、
`has_more`、`next_cursor`、覆盖说明与 `rerank_status`（配置重排服务后自动启用；
失败只降级排序，不把检索变成失败）。下一轮历史准备只保留正文与显式论断，并清理旧消息
  里落库的证据清单与来源列表。
- 动态脚本由生成器产生，确认后才执行；已知失败保留尝试历史，用户可明确重试。
- 只读讨论模式仅开放 `search_knowledge`；模型跳过工具时运行器以本轮输入补一次检索，
  远程查询只发送公开方法与设计术语。首次检索前，模型可对未明确的比较目标返回精确控制
  信号并在正常结束时产生应用固定追问；额外正文、截断或已检索时仍走原门禁。回答末尾的
  `claims` 围栏只用于内部收口和证据面板，不进入用户正文。
- 方法讨论将要采用的最终正文或引用重写明确返回 `finish_reason=length` 时返回
  `answer_incomplete`；供应商未上报结束原因时保持原有兼容路径。流式半截正文不会下发给用户，
  证据和来源仍随正式重试提示落库，刷新、游标续接和证据面板可继续查看；该提示不能保存到
  本地知识库。空检索与检索不可用继续优先于截断判定。
- 中断、成功、取消或无法核验的运行拒绝重跑；不把复制卡恢复 pending。
- 新确认请求独立恢复并核验原运行，不依赖 GET 恢复的请求上下文。
- 执行前持久化 running；成功事实先于后处理持久化。执行后的未知记录/消息异常保留卡片领取，
  不隐式重新执行。
- 无身份旧卡只在当前确认请求中沿兼容路径记录本次执行，不倒推原准备身份；刷新恢复仍使其过期。

## 受控单细胞五阶段

```text
POST /api/sessions/{sid}/local-input（无 LLM）
  → 校验 10x 目录/CSV → WorkflowManager → sc_qc.run_sc_qc
  → chat_service.register_qc_result → 证据与消息落库
QC：preview → approve（人工）→ filter（绑定精确细胞选择）
PCA：执行 → dimensions（人工维度记录）
聚类：neighbors / Louvain / UMAP → review（人工探索性接受）
marker：独立授权的全细胞 Presto marker → 结果待复核
```

约束：

- 每个阶段都需要独立授权；审批依据绑定输入、产物与身份。
- 阶段失败保留脚本、日志和元数据，不自动修复、重跑或命名细胞类型。
- 完成态产物由 `src/analysis/stage_verify.py` 校验；复核有效性由
  `src/analysis/review_standing.py` 与 `src/analysis/review_facts.py` 判定。
- QC 预览/完整性校验在 `src/analysis/qc_preview.py`；PCA 使用 dimension binding；
  聚类复核绑定已完成尝试；marker 复核通过 `src/analysis/sc_marker_reviews.py` 装配绑定视图。
- 已完成的父证据按授权时的快照校验，不因下游推进而失效。
- 单簇资料预览（`/runs/{sid}/{rid}/clusters/{attempt}/summary`）只复用已校验 marker 产物与当前接受复核，
  返回确切身份、摘要、版本与接收端。接收端同时给出可读 `host:port` 标签和覆盖供应商、型号、端点哈希的
  完整版本指纹，标签不含 userinfo、路径、查询串或凭据，任一变化都要重新预览。
  `POST /api/chat` 仅在显式 `discussion` 下按该身份重算并一次性注入；新提交在会话锁内重读会话、解析背景与
  簇、完成注册，`marker` 复核写入也走同一会话锁。锁跨整个 worker 生成期，到 worker 收尾释放，不随客户端
  连接退出提前释放，因此归档、删除、确认、本地输入和并发新提交都会按忙返回 409；同一 `submission_id`
  的快路回放在拿锁前完成。异常中断时已落库的部分回答同样只带本地绑定。带引用时冻结本轮聊天客户端与型号，
  检索只绑定提交时启用的
  本机资料库，远程、服务端或关闭时本轮提示检索不可用。原始摘要不进入历史、压缩摘要与下一轮；带引用的
  助手答复在 `prepare_history` 换成无内容占位，历史只留可指回原运行/尝试的本地绑定。同一 `submission_id`
  按完整请求字段回放，不重新校验源文件或复核。

## 文献证据问答（按需检索）

```text
POST /api/chat
  → 比较目标未知且首轮无工具（精确控制信号）→ 应用固定追问 → done
  → 智能体按需调用 search_knowledge（tool_status search_knowledge）
  → 检索过的回合等工具结果回来再生成正文
  → 正文按 [E#] 引用校验 → 方法讨论校验 claims 支撑 → 证据包落库 → done
```

`citation_invalid` 只提示展开证据面板，不把证据标题/片段/来源路径写进正文。

`POST /api/chat` 不再接收重排开关。配置了 `KNOWLEDGE_RERANK_*` 就每轮自动重排；
未配置时不构造重排器。结果通过 `rerank_status` 返回，并在证据区展示。

检索工具与普通对话共用同一证据包和同一引用校验。检索失败报
`knowledge_unavailable`；空结果报 `insufficient_evidence`；引用无效重试一次后报
`citation_invalid`；显式关闭与未装配分别报 `knowledge_disabled` /
`knowledge_unconfigured`。方法讨论进一步要求可追溯的 claims 论断，显式声明证据不足时
不再补写正文。证据不足包仍保留证据和来源供面板查看，但桌面端只允许保存
`supported_answer`。旧消息里的 `chat_mode=knowledge_qa` 只用于渲染兼容，不再选择独立链路。

`search_knowledge` 按意图选择 `answer`（默认，8 条完整证据/硬上限 12）、`survey`
（约 20 个去重来源、每源最多 2 段节选）或 `exhaustive`（每页最多 50 个来源，
返回 `has_more`/`next_cursor`，覆盖说明不承诺找全）。`sources_only=true` 先取来源
清单，`source_id` 再取单个来源正文；游标绑定查询指纹，不能跨查询复用。

混合评测用例在 `evals/knowledge_tool_cases.jsonl`，入口
`python -m evals.run_knowledge_tool_eval`，三层分开：
`--scripted` 用脚本化 LLM + 假工作流只验证运行器契约；`--tools` 用真实模型 +
假工作流只报告工具选择与格式（`--live` 为弃用别名）；`--e2e` 才使用真实
WorkflowManager 与真实检索，只跑文献用例并报告回答与引用质量，基线比较仅在
同版本端到端报告之间生效。

## 记录、快照与溯源

- `WorkflowRecorder` 写 `.wrroc/<run_id>/workflow.json`。
- 每次运行在 `meta.provenance` 记录模式、构建标识、版本、commit/dirty、脚本 SHA-256、
  输入输出哈希、环境指纹和采集时间；打包模式读取 `build-info.json`，源码模式记录 Git
  commit。分析胶囊 `meta.json` 写同一份摘要。动态运行整体成功、整体结果未明确失败且存在
  成功 `Rscript` 步骤时，Git 与打包模式的运行溯源均采用该步骤脚本，打包配方也采用同一稿；
  审批准备稿及源 WRROC 不改写，胶囊缺失仍可回查步骤。旧记录没有该证据时，recorder 保留
  动态稿、胶囊、登记 `script.R` 的回退，replay 只保留动态稿和胶囊回退。
- 非单细胞运行结束不再自动创建 worktree/分支。`SnapshotManager` 的根目录解析到主仓库
  公共 Git 目录的父目录，并兼容分散在旧开发工作树里的 `snapshot/<run_id>`。
- `ReplayWorkspace` 在会话分析根下组装 `replays/<run_id>/recipe.json` 和 `script.R`，
  只查看、不执行；已有目录不覆盖。文件先在临时 staging 目录备齐再发布，但脚本与
  `copied_inputs` 只记录发布后的 `inputs/`、`outputs/` 路径。单细胞运行只记录溯源，
  不建快照。`.wrroc` 从运行目录读取，Git 模式再用 `git rev-parse --show-toplevel`
  定位工作树根并从该根执行 `git archive`；已有普通快照在子目录 Git 模式下必须匹配
  归档的路径、类型和内容，额外本地文件保留，不一致时原目录不变并返回
  `git_archive_mismatch`。真正的空提交、旧 worktree、Git 根快照与打包配方继续走原
  入口，Git 根已有普通快照的 `commit=None` 直接调用和旧根 `git_worktree` 返回保持
  不变。子目录只接受 Git 实际登记到当前运行目录 `snapshots/<run_id>` 的旧 worktree，
  其他记录目录的同名分支不复用，旧 worktree 内的本地编辑原样保留。nested 的
  `snapshots` 祖先及普通快照中的归档必需路径出现 junction/reparse point 时，在读取
  登记或加锁前拒绝。工作树根查询超时、系统错误、非零返回或空输出导致 provenance
  无法验证时，可读的已登记 package 模式仍组装包复现或复用已有普通快照；明确 Git
  模式返回 `git_archive_error`，不会从运行子目录归档或放行普通快照。
  并发发布在 `snapshots/.snapshot-publish.lock` 下复核并原子发布，锁只协调
  CellSpatio 复现进程，成功后复用完整快照，不保证与外部进程的竞态。
- recorder 的 run 表为实例级 ContextVar，实例之间不共享。
- `python -m src.cli.replay <run_id>` 默认只恢复/组装；`--execute` 才重跑，
  打包模式使用内置 `runtime/`。新配方顶层及溯源 `script_sha256` 均为路径重写前成功稿
  的哈希；`--execute` 对有权威步骤的运行独立重渲染成功稿，按实际组装规则比较
  `script.R`，再核对两处声明。存在 `copied_inputs` 时才按副本映射比较，不根据
  `inputs/` 目录是否存在猜测。随后校验原输入和实际使用的副本，执行后校验输出哈希。
  没有权威步骤的既有合法配方保持 04 的输入校验和执行入口，不启用新增身份强检。
  身份不符时不调用执行器，并提示用 `--analysis-root` 在新目录重新组装。
  `--copy-inputs` 才复制输入，副本位置只从工作区和原记录推导。旧版临时路径配方明确
  报错，不迁移；需用 `--analysis-root` 指定新的分析根重新组装，以保留现有目录。
  组装和重跑前共用工作区边界校验，拒绝经链接离开分析根的复现目录及输出目标。
- `python -m src.cli.replay <run_id> --stages --session <sid>` 只读列出已完成单细胞阶段
  的脚本、元数据和产物指纹，不补跑缺少的父阶段。
- `python -m src.cli.snapshot audit [--size]` 盘点 Git 快照与打包 `replays/`；
  `prune` 默认 dry-run，必须 `--orphans` 或 `--run-id` 加 `--apply` 才删除。
- `python -m src.cli.records export session|project <id> --out record.zip` 导出记录；
  `--hash` 计算现存文件 SHA256，`--redact` 显式脱敏路径。

## 确认卡状态

动作/状态常量的唯一来源是 `src/ui/confirm_protocol.py`，前端对应
`web/src/lib/confirmState.ts`。跨层漂移由 `tests/unit/test_confirm_contract.py` 拦截。
确认请求必须重新核验会话、脚本、参数和绑定，不能只信前端回传。
