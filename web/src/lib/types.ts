/** 与 src/api/* 实际响应逐字段对齐的线路类型。 */

export interface Project {
  id: string
  label: string
  kind: 'local'
  root_path: string | null
  created_at: string
  updated_at: string
  archived_at: string | null
  session_count: number
}

/** GET /api/projects/{id}/background：五个可选研究背景字段。 */
export interface ProjectBackground {
  project_id: string
  version: number
  species: string | null
  tissue: string | null
  research_question: string | null
  experimental_design: string | null
  method_preferences: string | null
  updated_at: string | null
}

export interface ProjectBackgroundResponse {
  background: ProjectBackground
}

/** POST /api/projects/{id}/background/preview：本轮将附加的文本与接收方。 */
export interface ResearchContextPreview {
  project_id: string
  version: number
  fields: string[]
  text: string
  recipient: { provider: string; model: string }
}

/** POST /api/chat 携带的研究背景选择；版本来自预览。 */
export interface ResearchContextSelection {
  project_id: string
  version: number
  fields: string[]
}

export interface ClusterRecipient {
  provider: string
  model: string
  endpoint: string
  endpoint_label: string
}

export interface ClusterContextIdentity {
  project_id: string
  session_id: string
  run_id: string
  cluster_attempt_id: string
  marker_attempt_id: string
  cluster_id: string
  review_id: string
}

/** 落库到结果里的本地来源引用；只含身份与版本，不含摘要。 */
export type SelectedClusterBinding = ClusterContextIdentity & { version: string }

/** GET …/clusters/{attempt}/summary：本轮实际发送的摘要与接收方。 */
export interface ClusterPreview {
  identity: ClusterContextIdentity
  summary: string
  version: string
  recipient: ClusterRecipient
}

/** POST /api/chat 的单簇资料引用；形状来自预览。 */
export type ClusterContextSelection = SelectedClusterBinding & { recipient: ClusterRecipient }

/** 运行详情 URL 中用于精确回查的簇定位参数。 */
export interface ClusterFocus {
  cluster_attempt_id: string
  marker_attempt_id: string
  cluster_id: string
}

/** 标题来源：default=未命名，explicit=用户/调用方命名，derived=首条消息截断，model=模型生成。 */
export type TitleSource = 'default' | 'explicit' | 'derived' | 'model'

export interface SessionSummary {
  id: string
  title: string
  title_source: TitleSource
  updated_at: string
  message_count: number
  project_id: string | null
  project_label?: string | null
  pinned: boolean
  archived_at: string | null
}

export type StageStatus =
  | 'unknown'
  | 'pending'
  | 'blocked'
  | 'running'
  | 'review'
  | 'done'
  | 'failed'

export interface StageEntry {
  id: string
  label: string
  status: StageStatus
  updated_at: string | null
}

export interface SessionStages {
  run_id: string | null
  stages: StageEntry[]
}

/** GET /api/projects/{id}/runs：项目只读运行索引。 */
export interface RunInputSummary {
  name: string | null
  cells: number | null
  features: number | null
  zero_count_cells: number | null
  warnings: string[]
  files: { name: string; bytes: number | null; sha256: string | null }[]
}

export interface ProjectRunSummary {
  project_id: string
  session_id: string
  session_title: string | null
  session_archived_at: string | null
  run_id: string
  revision: number
  last_activity_at: string | null
  input: RunInputSummary
  stages: StageEntry[]
}

export interface ProjectRunsResponse {
  project: { id: string; label: string; archived_at: string | null }
  runs: ProjectRunSummary[]
}

export interface RunReviewFact {
  status: string
  current: boolean
  reason: string | null
  reviewer?: string | null
  created_at: string | null
  invalidated_reason: string | null
  evidence_reason?: string | null
}

export interface RunAttempt {
  attempt_id?: string
  preview_id?: string
  status: string
  created_at: string
  finished_at: string | null
  tool_version: string | null
  parameters: Record<string, unknown> | null
  missing: string[]
  result: Record<string, unknown> | null
  review: RunReviewFact | null
  error?: string | null
  dims?: number[]
}

export interface RunReviewRecord {
  review_id: string
  outcome?: string
  dims?: number[]
  reason: string | null
  reviewer?: string | null
  created_at: string | null
  current: boolean
  invalidated_reason: string | null
}

export interface RunArtifact {
  name: string
  kind: 'image' | 'table' | 'record'
  bytes: number | null
  sha256: string | null
  registered: boolean
  attempt_id?: string
}

export interface ProjectRunStage {
  id: string
  label: string
  status: StageStatus
  updated_at: string | null
  execution_status: string | null
  review: RunReviewFact | null
  attempts: RunAttempt[]
  reviews: RunReviewRecord[]
  artifacts: RunArtifact[]
}

export interface ProjectRunDetail {
  project: { id: string; label: string; archived_at: string | null }
  session: { id: string; title: string | null; archived_at: string | null }
  run: ProjectRunSummary
  checklist: RunChecklistItem[]
  stages: ProjectRunStage[]
  blocked: string[]
  readonly: true
}

/** 运行详情只读检查项；通过只表示所列证据可核查。 */
export interface RunChecklistItem {
  id: string
  label: string
  status: 'recorded' | 'missing' | 'check' | 'invalidated'
  detail: string
  sources: { stage: string; attempt_id: string }[]
}

/** GET /api/projects/{id}/runs/{session}/{run}/clusters/{attempt}/umap：无逐细胞 barcode。 */
export interface ProjectRunUmap {
  run_id: string
  attempt_id: string
  pca_attempt_id: string | null
  filter_attempt_id: string | null
  status: string
  blocked: string[]
  cells: number | null
  clusters: number | null
  points: { x: number; y: number; cluster_id: string }[] | null
  cluster_sizes: { cluster_id: string; cells: number; proportion: number }[] | null
}

/** GET /api/status：状态栏遥测；未知字段为 null。 */
export interface StatusSnapshot {
  service: 'ok'
  model: string | null
  model_configured: boolean
  knowledge_backend: string | null
  disk_free: number | null
  disk_total: number | null
  active_runs: number
  active_titles: string[]
}

export interface Session {
  id: string
  title: string
  title_source: TitleSource
  created_at: string
  updated_at: string
  summary: string | null
  summary_upto: number
  downloaded_assets: DownloadedAsset[]
  project_id: string | null
  pinned: boolean
  archived_at: string | null
}

/** GET /api/{sessions|projects}/{id}/usage：产物 + .wrroc + snapshots 的只读汇总。 */
export interface UsageSummary {
  scope: 'session' | 'project'
  target_id: string
  bytes: number
  files: number
}

/** POST /api/sessions/{id}/local-input：登记本地输入并运行固定 QC。 */
export interface LocalInputResponse {
  message: WireMessage
  session: Session
  qc_run_id: string | null
  status: 'needs_confirmation' | 'error'
}

/** 后端只保证它是 dict；前端只在需要时读 access_path / asset_id / source。 */
export interface DownloadedAsset {
  asset_id?: string
  source?: string
  access_path?: string
  [key: string]: unknown
}

/** 历史消息里的图表项：plotly 字段名是 figure_json（区别于 chart 事件的 plotly_json）。 */
export type ChartItem =
  | { type: 'plotly'; figure_json: string }
  | { type: 'image'; image_b64: string }

/** results 是个 dict：charts 之外还可能有 statistics/data/returncode 等（一期不渲染）。 */
export interface MessageResults {
  charts?: ChartItem[]
  qc?: QcEvidence
  qc_artifacts?: Record<string, string>
  qc_run_id?: string
  /** 本轮实际使用的对话模式；旧消息没有该字段。 */
  chat_mode?: ChatMode
  knowledge_qa?: KnowledgeQAResult
  knowledge_evidence?: ChatKnowledgeResult
  /** 本轮引用的单簇资料来源；只含本地绑定身份与版本。 */
  selected_cluster?: SelectedClusterBinding
  [key: string]: unknown
}

/** 历史消息的对话模式；新轮次只写 chat，knowledge_qa 仅用于兼容旧数据。 */
export type ChatMode = 'chat' | 'knowledge_qa'

/** 旧版知识问答回答包：只用于渲染 0.1.x 已落库的旧会话结果。 */
export type KnowledgeQAOutcome =
  | 'supported_answer'
  | 'insufficient_evidence'
  | 'needs_context'
  | 'context_mismatch'
  | 'conflicting_evidence'
  | 'out_of_scope'

/** 对话工具检索的证据包（results.knowledge_evidence），只在本轮消息内展示。 */
export type ChatKnowledgeOutcome =
  | 'supported_answer'
  | 'sources_only'
  | 'insufficient_evidence'
  | 'knowledge_unavailable'
  | 'citation_invalid'
  | 'answer_incomplete'

export interface ChatKnowledgeEvidence {
  evidence_id: string
  chunk_id?: string
  reference_id?: string
  content?: string
  content_sha256?: string
  title?: string
  year?: string
  url?: string
  kind?: string
  source_id?: string
  /** 本地文档中的片段位置（如字符区间/页码）。 */
  locator?: string
  truncated?: boolean
}

export interface ChatKnowledgeSource {
  source_id: string
  title?: string
  year?: string
  url?: string
  pmid?: string
  doi?: string
  species?: string
  tissue?: string
  technology?: string
  evidence_ids: string[]
}

export interface ChatKnowledgeClaim {
  text: string
  evidence_ids: string[]
}

export interface ChatKnowledgeResult {
  outcome: ChatKnowledgeOutcome
  evidence: ChatKnowledgeEvidence[]
  sources: ChatKnowledgeSource[]
  citations: string[]
  claims: ChatKnowledgeClaim[]
  /** 本轮召回范围；旧消息没有该字段。 */
  scope?: 'answer' | 'survey' | 'exhaustive'
  evidence_count?: number
  source_count?: number
  has_more?: boolean
  next_cursor?: string
  /** 后端给出的覆盖说明，前端原样展示。 */
  coverage_message?: string
  /** 指定来源正文请求时回填；用于区分单来源详情与分页列表。 */
  source_id?: string
  /** 本轮重排结果；旧消息没有该字段。 */
  rerank_status?:
    | 'disabled'
    | 'not_applicable'
    | 'applied'
    | 'partial'
    | 'fallback_timeout'
    | 'fallback_error'
  /** 本次检索实际命中本地资料或服务器共享文献库。 */
  corpus?: 'local' | 'server'
}

export interface KnowledgeQAClaim {
  claim_id: string
  text: string
  evidence_ids: string[]
  /** 证据直接陈述还是由证据推出的判断 */
  basis: 'fact' | 'inference'
}

export interface KnowledgeQAEvidence {
  evidence_id: string
  chunk_id: string
  reference_id: string
  content: string
  content_sha256: string
  file_path: string
  source_id: string
  title: string
  year: string
  kind: 'abstract' | 'document'
  url: string
}

export interface KnowledgeQASource {
  source_id: string
  pmid: string
  doi?: string
  species?: string
  tissue?: string
  technology?: string
  title: string
  year: string
  url: string
  evidence_ids: string[]
}

export interface KnowledgeQAResult {
  answer_id: string
  schema_version: string
  session_id?: string | null
  question_message_id?: number | null
  status: 'success' | 'error' | 'interrupted'
  outcome: KnowledgeQAOutcome | null
  answer: string
  question?: string
  created_at?: string
  claims: KnowledgeQAClaim[]
  limitations: string[]
  clarifications: string[]
  evidence: KnowledgeQAEvidence[]
  sources: KnowledgeQASource[]
  error?: { stage: string; message: string }
  config?: Record<string, unknown>
}

export interface QcEvidence {
  tool_version: string
  stage: 'qc_review'
  scientific_status: 'unreviewed'
  filtered: false
  cells: number
  features: number
  zero_count_cells: number
  mt_symbol_resolved: boolean
  warnings: string[]
  versions: string[]
  metrics: Record<string, { available: number; min: number | null; median: number | null; max: number | null }>
}

export interface QcThresholds {
  n_feature_min: number
  n_feature_max: number
  percent_mt_max: number
  n_count_min: number | null
  n_count_max: number | null
}

export interface QcPreview {
  preview_id: string
  params: Omit<QcThresholds, 'percent_mt_max'> & { percent_mt_max: string }
  summary: { total: number; kept: number; excluded: number; excluded_percent: number; reason_counts: Record<string, number>; blocked: string[]; filtered: false }
  status: 'pending' | 'approved' | 'rejected'
  binding_sha256: string
  approved_at: string | null
  rejected_at?: string | null
  reviewer?: string | null
  reason: string | null
}

export interface QcReviewState {
  run_id: string
  revision: number
  qc: QcEvidence
  active_preview: QcPreview | null
  approvals: QcPreview[]
  blocked: string[]
  attempts: FilterAttempt[]
  pca_running: boolean
  cluster_running: boolean
  marker_running: boolean
}

export interface PcaState {
  run_id: string
  filter_attempt_id: string
  protocol: Record<string, unknown>
  tool_version: string
  binding_sha256: string | null
  source_summary: { cells: number; features: number } | null
  blocked: string[]
  attempts: {
    attempt_id: string
    binding_sha256: string
    status: FilterAttempt['status']
    created_at: string
    finished_at: string | null
    result: { cells?: number; features?: number; selected_features?: number; usable_features?: number; actual_pcs?: number; pc_reduction_reason?: string; versions?: string[]; error?: string; elapsed_seconds?: number; scientific_status?: string } | null
  }[]
}

export interface ClusterAcceptance {
  review_id: string
  cluster_attempt_id: string
  binding_sha256: string
  record_version: string
  source_revision: number
  accepted: true
  reason: string
  created_at: string
  invalidated_reason?: string | null
}

export interface ClusterAcceptanceState {
  revision: number
  record_version: string
  binding_sha256: string | null
  blocked: string[]
  current: ClusterAcceptance | null
  history: ClusterAcceptance[]
  latest_decision: ReviewFact | null
}

export interface ClusterReviewState {
  run_id: string
  cluster_attempt_id: string
  record_version: string
  revision: number
  stage: 'cluster_review'
  scientific_status: 'unreviewed'
  binding_sha256: string | null
  evidence: { cells: number; clusters: number; cluster_sizes: { cluster_id: string; cells: number; proportion: number }[]; versions: string[] } | null
  blocked: string[]
  current: ClusterAcceptance | null
  history: ClusterAcceptance[]
  latest_decision: ReviewFact | null
}

export interface ReviewFact {
  decision: 'accepted' | 'rejected'
  reason: string
  created_at: string
  source_revision: number
  invalidated_reason: string | null
}

export interface MarkerCandidate {
  cluster_id: string
  feature_key: string
  feature_id: string
  symbol: string
  p_val: number
  avg_log2FC: number
  'pct.1': number
  'pct.2': number
  p_val_adj: number
}

export interface MarkerPage {
  attempt_id: string
  binding_sha256: string
  scientific_status: 'unreviewed'
  total: number
  offset: number
  limit: number
  rows: MarkerCandidate[]
}

/** 单簇候选：探索性解释，不是细胞类型结论。 */
export interface ClusterCandidate {
  cell_type: string
  ontology: string[]
  matched_markers: string[]
  tissues: string[]
  pmids: string[]
  applicable: 'yes' | 'no' | 'unknown'
  evidence: {
    evidence_id: string | null
    title: string | null
    year: string | number | null
    url: string | null
    source_id: string | null
    evidence_key: string
    relation: 'support' | 'conflict' | 'unknown'
  }[]
}

export interface ClusterCandidates {
  run_id: string
  revision: number
  attempt_id: string
  marker_attempt_id: string
  cluster_id: string
  status: string
  blocked: string[]
  review: { review_id: string; decision: 'accepted' | 'rejected'; reason: string; created_at: string } | null
  markers: { symbol: string; avg_log2FC: number }[]
  candidates: ClusterCandidate[]
  notes: string[]
  evidence_version: string
  unknown: boolean
}

/** 暂定细胞类型记录；current=false 时只能当历史看。 */
export interface ClusterAnnotation {
  annotation_id: string
  cluster_id: string
  kind: 'label' | 'unknown'
  label: string
  reason: string
  created_at: string
  marker_attempt_id: string
  marker_review_id: string
  evidence_version: string
  current: boolean
  invalidated_reason: string | null
}

export interface ClusterAnnotationList {
  run_id: string
  cluster_attempt_id: string
  annotations: ClusterAnnotation[]
}

export interface ClusterAnnotationResponse {
  annotation: ClusterAnnotation
}

export interface MarkerState {
  run_id: string
  cluster_attempt_id: string
  revision: number
  stage: 'marker_review'
  scientific_status: 'unreviewed'
  binding_sha256: string | null
  review: { review_id: string; record_version: string; accepted: true } | null
  cluster_review: ClusterReviewState
  protocol: Record<string, unknown>
  tool_version: string
  blocked: string[]
  attempts: {
    attempt_id: string
    review_id: string
    binding_sha256: string
    status: FilterAttempt['status']
    created_at: string
    finished_at: string | null
    source_revision: number
    claim_revision: number
    invalidated_reason: string | null
    error: string | null
    review: ReviewFact | null
    result: {
      cells: number; features: number; clusters: number; marker_rows: number
      positive_rows: number; negative_rows: number; versions: string[]
      plot_features: string[]; backend: string
      cluster_summary: { cluster_id: string; cells: string; rest_cells: string; result_status: string; positive_markers: string; negative_markers: string }[]
    } | null
  }[]
}

export interface PcaDimensionReview {
  review_id: string
  pca_attempt_id: string
  binding_sha256: string
  record_version: string
  source_revision: number
  dims: number[]
  reason: string
  created_at: string
  message_id: number | null
  invalidated_reason?: string | null
}

export interface ClusterState {
  run_id: string
  pca_attempt_id: string
  revision: number
  protocol: Record<string, unknown>
  tool_version: string
  stage: 'cluster_review'
  scientific_status: 'unreviewed'
  binding_sha256: string | null
  selection: { review_id: string; dims: number[]; record_version: string } | null
  source_summary: { cells: number; actual_pcs: number; n_epochs: number } | null
  blocked: string[]
  attempts: {
    attempt_id: string
    review_id: string
    binding_sha256: string
    status: FilterAttempt['status']
    created_at: string
    finished_at: string | null
    source_revision: number
    claim_revision: number
    dims: number[]
    invalidated_reason: string | null
    error: string | null
    result: { cells: number; clusters: number; n_epochs: number; seurat_threads: number; versions: string[]; cluster_sizes: { cluster_id: string; cells: number; proportion: number }[] } | null
  }[]
}

export interface PcaDimensionsState {
  run_id: string
  filter_attempt_id: string
  attempt_id: string
  record_version: string
  stage: 'pca_review'
  scientific_status: 'unreviewed'
  revision: number
  binding_sha256: string | null
  evidence: { actual_pcs: number; stdev: { pc: string; stdev: number }[] } | null
  blocked: string[]
  current: PcaDimensionReview | null
  history: PcaDimensionReview[]
}

export interface FilterAttempt {
  attempt_id: string
  preview_id: string
  status: 'running' | 'completed' | 'failed' | 'interrupted'
  directory: string
  created_at: string
  finished_at: string | null
  result: { cells?: number; features?: number; error?: string; versions?: string[]; scientific_status?: string; artifacts?: Record<string, { path: string; bytes: number; sha256: string }> } | null
}

export type PendingScriptStatus = 'pending' | 'confirmed' | 'cancelled' | 'expired'

export interface PendingScript {
  /** 新卡片关联的本地运行记录；旧卡片可能没有此字段。 */
  run_id?: string
  script: string
  analysis_type: string | null
  params: Record<string, unknown>
  method_context: unknown
  user_request: string
  status: PendingScriptStatus
}

export type Role = 'user' | 'assistant'

export interface WireMessage {
  id: number
  session_id: string
  seq: number
  role: Role
  content: string
  timestamp: string
  results: MessageResults | null
  pending_script: PendingScript | null
}

export interface KbStats {
  initialized: boolean
  error?: string
  [key: string]: unknown
}

export type OllamaState =
  | 'ready'
  | 'starting'
  | 'downloading'
  | 'idle'
  | 'stopped'
  | 'unavailable'
  | 'failed'
  | 'needs_model'
  | 'error'

export interface OllamaStatus {
  state: OllamaState
  managed: boolean
  detail: string
}

export interface EnvStatus {
  rscript: string | null
  kb_path: string
  kb_ok: boolean
  /** 运行态：恰好三键（state/managed/detail），不得加第 4 个键 */
  ollama: OllamaStatus
  /**
   * 启动模式（配置态，故与 ollama 平级而非嵌进去）：
   * - `eager` = 随程序启动预热，不做空闲自动关闭
   * - `lazy`  = 按需唤起 + 空闲自动关闭（默认）
   */
  ollama_start_mode: 'eager' | 'lazy'
}

export interface SidebarResponse {
  kb_stats: KbStats
  env: EnvStatus
  soft_warn: boolean
  workspace?: WorkspaceInfo
}

/** GET /api/workspace、/api/sidebar：当前请求所属工作区，不包含 token。 */
export interface WorkspaceInfo {
  id: string | null
  kind: 'ephemeral' | 'persistent' | null
  principal_kind?: 'visitor' | 'account'
  label: string
  created_at: string | null
  expires_at: string | null
  remaining_seconds: number | null
  expired: boolean
}

export interface WorkspaceResponse {
  workspace: WorkspaceInfo
}

export interface LoginResponse extends WorkspaceResponse {
  account: { username: string }
}

export interface MessagesResponse {
  session: Session
  messages: WireMessage[]
  /** GET ?restore=1 时：可核验运行绑定的卡片保留 pending；旧卡或错配卡过期。 */
  pending_script: PendingScript | null
  soft_warn: boolean
}

/** POST /api/chat/turns/{turn_id}/stop：停止意图已受理（幂等）。 */
export interface StopTurnResponse {
  turn_id: string
  stopped: boolean
}

export type ConfirmAction = 'script_confirm' | 'script_cancel' | 'data_confirm'

export interface ScriptConfirmRequest {
  session_id: string
  action: 'script_confirm' | 'script_cancel'
  /** 卡片消息 id：后端据此锁定要执行的脚本，避免多标签页执行错卡 */
  message_id?: number
}

export interface DataConfirmRequest {
  session_id: string
  action: 'data_confirm'
  source: string
  asset_id: string
  query?: string
}

export type ConfirmRequestBody = ScriptConfirmRequest | DataConfirmRequest

export interface DataCandidate {
  source: string
  asset_id: string
  title: string
  asset_type: string
  reason: string
  description: string
  metadata: Record<string, unknown>
}

/** SSE chart 事件载荷（字段名 plotly_json，与 ChartItem.figure_json 不同）。 */
export interface ChartEventPayload {
  type: 'chart'
  plotly_json?: string
  image_b64?: string
}

/** chart 事件 → 历史消息用的 ChartItem（统一渲染入口）。 */
export function chartFromEvent(event: ChartEventPayload): ChartItem {
  if (event.plotly_json !== undefined) {
    return { type: 'plotly', figure_json: event.plotly_json }
  }
  return { type: 'image', image_b64: event.image_b64 ?? '' }
}

export interface ScriptCardPayload {
  message_id: number
  script: string
  analysis_type: string | null
  params: Record<string, unknown>
  method_context: unknown
  user_request: string
  status: PendingScriptStatus
}

export interface DataCardPayload {
  message_id: number
  candidates: DataCandidate[]
  query: string
  message: string
}

export interface KnowledgeDocument {
  doc_id: string
  title: string
  source_kind: 'document' | 'saved_answer' | 'run_summary'
  project_id: string | null
  status: 'ready' | 'failed'
  error: string
  size_bytes: number
  mime_type?: string
  created_at: string
  indexed_at?: string
  updated_at: string
}

export interface KnowledgeLibraryView {
  documents: KnowledgeDocument[]
  stats: { documents: number; ready: number; bytes: number; max_bytes: number }
}

export interface KnowledgeSettingsView {
  backend: 'local' | 'remote' | 'off' | 'server'
  remote_url: string
  has_token: boolean
}

export interface LlmModel {
  id: string
  name: string
  efforts: string[]
  effort_param: 'reasoning_effort' | 'thinking' | ''
}

export interface LlmPreset {
  id: string
  label: string
  client: 'openai' | 'zhipuai'
  base_url: string
  effort_param: 'reasoning_effort' | 'thinking' | ''
  models: LlmModel[]
  connected: boolean
}

export interface LlmSettingsView {
  provider: string
  model: string
  base_url: string
  reasoning_effort: string
  onboarded: boolean
  configured: boolean
  connected: string[]
  disabled_models: Record<string, string[]>
  presets: LlmPreset[]
}
