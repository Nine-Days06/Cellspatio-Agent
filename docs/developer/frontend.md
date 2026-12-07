# 前端

[← 返回开发文档目录](README.md)

前端位于 `web/`，技术栈为 React 18 + Vite + TypeScript + Tailwind 4 + zustand。

## 目录

| 路径 | 职责 |
|---|---|
| `web/src/App.tsx` | 路由容器：`/`、`/workspace`、`/runs`、`/knowledge`、`/settings` 共用常驻 `AppShell`（在页面 key 之外，切页不重建）；桌面根路径直接渲染工作台，hosted 根路径渲染首页；`/login` 无壳 |
| `web/src/pages/HomePage.tsx` | hosted 启动页：登录 / 试用 / 进入工作区；桌面端不再使用 |
| `web/src/pages/SettingsPage.tsx` | 统一设置：主题、数据目录与运行时、模型、知识连接；hosted 隐藏仅桌面项 |
| `web/src/components/OnboardingWizard.tsx` | 桌面首次启动三步引导：模型 → 知识库（local/remote，可选）→ 完成；由工作台挂载，可跳过 |
| `web/src/components/LlmSettingsForm.tsx` | 供应商预设 + 模型 + BaseURL + API Key，测试连接与清除 Key；按供应商启用/禁用模型；桌面 Key 走凭据管理器 |
| `web/src/components/ComposerModelPicker.tsx` | 桌面输入框工具区：跨供应商模型菜单（只列已连接且未禁用）与按模型档位的推理强度，复用 `ContextMenu` |
| `web/src/components/ResearchContextPicker.tsx` | 输入区研究背景选择：按项目读取五个可选字段，勾选后预览实际附加文本、接收方与版本；未归类会话说明需先移动到项目；关闭、切换项目/会话或发送后清空；勾选未预览时拦截发送 |
| `web/src/lib/researchContext.ts` | 研究背景五个字段的名称与顺序唯一前端清单，侧栏设置与输入区选择共用 |
| `web/src/components/SelectedClusterPreview.tsx` | 单簇资料预览与已装入附件：显示实际发送摘要、运行/聚类尝试/marker 尝试/簇、provider/model/可读 `endpoint_label` 与本机检索范围；确认只装入同源会话，发送一次后移除 |
| `web/src/lib/selectedCluster.ts` | 单簇绑定的类型判断、预览到发送选择转换、历史回链查询与检索范围文案 |
| `web/src/lib/selectedClusterHandoff.ts` | 运行详情到 ChatPage 的会话级内存交接：摘要不写 URL/localStorage，目标会话只消费一次 |
| `web/src/pages/LoginPage.tsx` | 管理账户登录；成功进入永久工作区 |
| `web/src/pages/ChatPage.tsx` | 工作台：项目栏 + 记录流 + 状态栏（标题栏/导航由 `AppShell` 提供）；输入区含只读方法讨论开关；可消费运行详情装入的同源单簇资料，强制方法讨论且仍需用户发问；项目栏可手动收起，`md+` 内联、窄屏抽屉；桌面优先恢复上次会话；切换会话复位讨论模式与待发附件 |
| `web/src/pages/RunsPage.tsx` | 项目运行只读页：`?project=&session=&run=` 定位运行，`?compare=1&left=&right=` 进入并排核对；簇历史回链额外用 `cluster_attempt=&marker_attempt=&cluster_id=` 精确定位原尝试与簇，缺失时明确失效且不回退最新；展示跨会话运行索引、阶段尝试、人工复核历史与经校验产物；不执行 R、不审批、不登记 |
| `web/src/components/RunComparison.tsx` | 并排核对两条运行：输入文件按 bytes+sha256 判定同源，仅在一致时并排参数/指标与静态诊断，执行与复核状态分两列；只读 |
| `web/src/components/RunArtifactViewer.tsx` | 经校验产物按需打开：图片/文本预览、缺失禁用、错误提示不自动修复；运行页与对比页共用 |
| `web/src/lib/stageLabels.ts` | 阶段状态中文文案与执行状态标签的唯一来源；阶段脊柱、运行页、对比页共用 |
| `web/src/lib/runComparison.ts` | 对比纯逻辑：输入身份判定、按工具版本标注可比/不可比、缺失值不填零；`runComparison.test.ts` 覆盖 |
| `web/src/components/ClusterExplorer.tsx` | 运行详情内的只读聚类探索：按已完成尝试渲染交互式 UMAP（点选/簇列表选中同一簇）、该簇 marker 候选与执行/复核两行事实；仅当前接受复核可生成候选并记录暂定选择/未知；接受复核后可预览并引用到同源方法讨论；历史 `focus` 精确选择原聚类/marker 尝试，缺失时明确失效不回落最新；切换尝试清空选择与在途预览，失败时只提供已校验静态诊断图 |
| `web/src/components/MarkerReview.tsx` | marker 复核与候选表；`MarkerTable` 支持 `clusterId` 只读过滤，绑定 run + 聚类尝试 + marker 尝试 |
| `web/src/components/AppChrome.tsx` | 共享外壳：`AppShell`（标题栏 + 导航 + 内容槽 + 可选页脚）/ `AppTitleBar`（桌面含窗口按钮与拖拽区）/ `AppRail`（窄屏底部横栏、`md+` 左侧竖栏）/ `StatusBar` / `AppFooter`；工作台栏的项目按钮切换项目栏显隐 |
| `web/src/lib/routeState.ts` | 会话级路由状态：内存版滚动位置与局部 UI 状态（`useRouteState`/`useRememberScroll`），整页刷新即清空 |
| `web/src/lib/queries.ts` | TanStack Query 查询层：sessions/projects/project-background/messages/sidebar/stages/project-runs/knowledge 的 key 与 hooks，只读列表 staleTime 30s |
| `web/src/lib/commands.ts` | 单一命令注册表：菜单、命令面板、全局快捷键都从这里取动作 |
| `web/src/components/GlobalCommands.tsx` | 全局快捷键与 `cellspatio://menu` 菜单事件到命令注册表的桥接 |
| `web/src/lib/paneLayout.ts` + `web/src/components/Splitter.tsx` | 三栏宽度夹取、持久化与拖动分隔条 |
| `web/src/components/ContextMenu.tsx` + `InlineRename.tsx` | 右键菜单与双击/F2 行内重命名 |
| `web/src/lib/useFileDrop.ts` + `web/src/components/DropOverlay.tsx` | 主区域全局拖放导入与覆盖层 |
| `web/src/lib/sessionPrefs.ts` | 会话内筛选/选中阶段/检查器/滚动等界面状态持久化 |
| `web/src/components/CommandPalette.tsx` | `Ctrl/Cmd+K` 全局命令面板：路由此地、会话/项目跳转、新建会话/项目 |
| `web/src/pages/KnowledgePage.tsx` | 桌面本地知识库：文档统计/筛选/导入/重试/删除、清空确认、local/remote/off 设置 |
| `web/src/lib/navigation.ts` | 无路由库的 `/`、`/login`、`/workspace`、`/runs`、`/knowledge`、`/settings` 切换、查询串订阅与 popstate |
| `web/src/components/UploadDialog.tsx` | 上传 CSV / 10x zip；hosted 前端只挡单文件 100 MB，桌面单用户不限 |
| `web/src/components/` | 会话、确认卡、阶段复核、图表、Markdown 等交互组件 |
| `web/src/components/ReasoningPanel.tsx` | 统一思考条：进行中指示、字数、预览、展开回看与耗时 |
| `web/src/lib/http.ts` | JSON 与 SSE 共用的请求/错误解析层 |
| `web/src/lib/sse.ts` | `/api/chat` 流式事件解析、`X-Turn-Id` 捕获、按游标续订与显式停止 |
| `web/src/lib/turnResume.ts` | 会话级 `sessionStorage` 挂起回合 `{turnId, cursor, submissionId?}` 读写；刷新后重试复用提交身份；`clearAllPendingTurns` 供登出清理 |
| `web/src/lib/api.ts` | 后端 API 封装 |
| `web/src/lib/types.ts` | 后端响应类型 |
| `web/src/lib/sessionWorkspace.ts` | 每会话首次 restore、历史接纳、激活边界与确认校验 |
| `web/src/lib/stageGate.ts` | 五阶段授权/复核的唯一判定面 |
| `web/src/lib/stageActivity.ts` | 自身/下游运行态推导 |
| `web/src/lib/useStageReview.ts` | generation、忙碌、轮询与父级刷新 |
| `web/src/lib/confirmState.ts` | 确认动作/状态常量与 `scriptStatusForAction` |
| `web/src/store/chat.ts` | 对话 zustand 状态；reset 统一切换/清空的 abort 与复位；断线按游标续订、停止走服务端 |
| `web/src/components/ThemeToggle.tsx` | 根元素 `.dark`；首屏恢复 `cellspatio-theme` |

## 约定

- HTTP 请求统一走 `web/src/lib/http.ts`；网络错误归一为 `ApiError(0)`，非 2xx 使用后端
  `detail`。
- 后端顶层响应键与 `web/src/lib/types.ts` 由
  `tests/unit/test_stage_wire_contract.py` 交叉校验；改字段时两边一起改。
- 阶段授权/复核不要在组件里另写判断，统一用 `stageGate.ts`；运行态用 `stageActivity.ts`。
- 确认动作/状态必须与 `src/ui/confirm_protocol.py` 保持同步，跑
  `tests/unit/test_confirm_contract.py`。
- 切换会话/清空状态必须经过 store 的私有 reset，避免遗漏 abort 和复位。
- 新增动作只改 `web/src/lib/commands.ts`；菜单动作 id 必须与 Rust 菜单表一致，未知 id 安全忽略。
- 临时工作区 410 时 `ChatPage` 必须显示“新建临时空间”；不能依赖 `/api/sidebar` 成功返回。
  桌面单用户（`isDesktop()`）不显示到期横幅、工作区摘要与账户退出，但仍显示上传入口。
- 桌面启动恢复只认 `cellspatio.lastSession`（仅 `window.__TAURI__` 存在时写入）；会话已删除或归档时回落到首个活动会话，不阻塞进入工作台。
- 外壳只负责标题、导航与状态展示；页面状态（会话、运行态、证据）由页面传入，不在 `AppChrome` 里另行请求。
- 主路由必须走 `AppShell`，页面只渲染内容区（不自建标题栏/页脚）；`AppShell` 在页面 key 之外常驻，不要为切页再加 `key` 或整体重挂载。
- 页面取数统一走 `web/src/lib/queries.ts` 的查询 hooks；变更后用 `queryClient.invalidateQueries` 失效，别在页面挂载时裸请求。
- 动效统一用 `web/src/index.css` 的 `--motion-*` 令牌与 `motion-*` 语义类，只动
  `opacity`/`transform`；组件不写内联动画，也不引运行时动画库。JS 里需要时长或
  reduced-motion 判断时用 `web/src/lib/motion.ts`（`MOTION_MS` / `prefersReducedMotion`），
  不要重复匹配 `matchMedia`。新增语义类或令牌时同步本节。弹窗用
  `.dialog-backdrop-motion` / `.dialog-popup-motion` / `.dialog-instant` 三个语义类；
  reduced-motion 只关位移/缩放/旋转，保留透明度与颜色过渡。

## 构建与测试

```powershell
cd web
npm run typecheck
npm run test
npm run build
```

构建产物输出到 `web/dist/`。纯前端单测用 vitest（jsdom，只收集
`src/**/*.test.{ts,tsx}`）。`package.json` 保留了 `test:e2e` 脚本，但当前工作树没有
Playwright 配置与用例。

## 开发模式限制

`web/vite.config.ts` 当前没有配置 `/api` 开发代理，源码中的请求使用相对路径。
直接运行 `npm run dev` 只能做纯 UI 调试，无法直接联调 :8600 后端。联调与验收以
`npm run build` 后由 `python -m src.api` 挂载 `web/dist/` 为准。
