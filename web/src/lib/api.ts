import type {
  ConfirmRequestBody,
  MessagesResponse,
  Session,
  SessionSummary,
  SessionStages,
  SidebarResponse,
  WireMessage,
  QcReviewState,
  QcThresholds,
  PcaState,
  PcaDimensionsState,
  ClusterState,
  ClusterAcceptanceState,
  ClusterCandidates,
  ClusterAnnotationList,
  ClusterAnnotationResponse,
  ClusterPreview,
  MarkerState,
  MarkerPage,
  LocalInputResponse,
  Project,
  ProjectBackground,
  ProjectBackgroundResponse,
  ProjectRunDetail,
  ProjectRunsResponse,
  ProjectRunUmap,
  ResearchContextPreview,
  UsageSummary,
  WorkspaceResponse,
  LoginResponse,
  KnowledgeLibraryView,
  KnowledgeSettingsView,
  LlmSettingsView,
  StatusSnapshot,
} from '@/lib/types'
import { jsonHeaders, requestJson, requestResponse } from '@/lib/http'
import { clearAllPendingTurns } from '@/lib/turnResume'

export { ApiError } from '@/lib/http'

const jsonInit = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: jsonHeaders,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

const archivedQuery = (includeArchived: boolean) =>
  includeArchived ? '?include_archived=1' : ''

export function listSessions(includeArchived = false): Promise<{ sessions: SessionSummary[] }> {
  return requestJson(`/api/sessions${archivedQuery(includeArchived)}`, { method: 'GET' })
}

export function fetchStages(sessionId: string): Promise<SessionStages> {
  return requestJson(`/api/sessions/${encodeURIComponent(sessionId)}/stages`, { method: 'GET' })
}

export function fetchStatus(): Promise<StatusSnapshot> {
  return requestJson('/api/status', { method: 'GET' })
}

export function createSession(title?: string, projectId?: string | null): Promise<{ session: Session }> {
  const body: Record<string, unknown> = {}
  if (title) body.title = title
  if (projectId !== undefined) body.project_id = projectId
  return requestJson('/api/sessions', jsonInit('POST', body))
}

export function deleteSession(sessionId: string): Promise<{ deleted: string }> {
  return requestJson(`/api/sessions/${encodeURIComponent(sessionId)}`, jsonInit('DELETE'))
}

export interface UpdateSessionBody {
  project_id?: string | null
  pinned?: boolean
  archived?: boolean
  title?: string
}

export function updateSession(sessionId: string, body: UpdateSessionBody): Promise<{ session: Session }> {
  return requestJson(`/api/sessions/${encodeURIComponent(sessionId)}`, jsonInit('PATCH', body))
}

export function fetchSessionUsage(sessionId: string): Promise<UsageSummary> {
  return requestJson(`/api/sessions/${encodeURIComponent(sessionId)}/usage`)
}

export function listProjects(includeArchived = false): Promise<{ projects: Project[] }> {
  return requestJson(`/api/projects${archivedQuery(includeArchived)}`, { method: 'GET' })
}

export function createProject(
  label: string | null,
  rootPath?: string | null,
): Promise<{ project: Project }> {
  return requestJson('/api/projects', jsonInit('POST', { label, root_path: rootPath || null }))
}

export interface UpdateProjectBody {
  label?: string
  root_path?: string | null
  archived?: boolean
}

export function updateProject(projectId: string, body: UpdateProjectBody): Promise<{ project: Project }> {
  return requestJson(`/api/projects/${encodeURIComponent(projectId)}`, jsonInit('PATCH', body))
}

export function fetchProjectUsage(projectId: string): Promise<UsageSummary> {
  return requestJson(`/api/projects/${encodeURIComponent(projectId)}/usage`)
}

export type ProjectBackgroundBody = Pick<
  ProjectBackground,
  'species' | 'tissue' | 'research_question' | 'experimental_design' | 'method_preferences'
>

export function fetchProjectBackground(
  projectId: string,
): Promise<ProjectBackgroundResponse> {
  return requestJson(`/api/projects/${encodeURIComponent(projectId)}/background`)
}

export function saveProjectBackground(
  projectId: string,
  body: ProjectBackgroundBody,
): Promise<ProjectBackgroundResponse> {
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/background`,
    jsonInit('PUT', body),
  )
}

export function clearProjectBackground(
  projectId: string,
): Promise<ProjectBackgroundResponse> {
  return requestJson(`/api/projects/${encodeURIComponent(projectId)}/background`, {
    method: 'DELETE',
  })
}

export function previewProjectBackground(
  projectId: string,
  fields: string[],
): Promise<ResearchContextPreview> {
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/background/preview`,
    jsonInit('POST', { fields }),
  )
}

export function fetchProjectRuns(projectId: string): Promise<ProjectRunsResponse> {
  return requestJson(`/api/projects/${encodeURIComponent(projectId)}/runs`)
}

export function fetchProjectRun(
  projectId: string,
  sessionId: string,
  runId: string,
): Promise<ProjectRunDetail> {
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}`,
  )
}

export function projectRunArtifactPath(
  projectId: string,
  sessionId: string,
  runId: string,
  stage: string,
  attemptId: string,
  name: string,
): string {
  return `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(stage)}/${encodeURIComponent(attemptId)}/${encodeURIComponent(name)}`
}

export function fetchProjectRunArtifact(
  projectId: string,
  sessionId: string,
  runId: string,
  stage: string,
  attemptId: string,
  name: string,
): Promise<Response> {
  return requestResponse(
    projectRunArtifactPath(projectId, sessionId, runId, stage, attemptId, name),
  )
}

export function fetchProjectRunUmap(
  projectId: string,
  sessionId: string,
  runId: string,
  attemptId: string,
): Promise<ProjectRunUmap> {
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}/clusters/${encodeURIComponent(attemptId)}/umap`,
  )
}

export function fetchClusterCandidates(
  projectId: string,
  sessionId: string,
  runId: string,
  clusterAttemptId: string,
  markerAttemptId: string,
  clusterId: string,
): Promise<ClusterCandidates> {
  const query = `marker_attempt_id=${encodeURIComponent(markerAttemptId)}&cluster_id=${encodeURIComponent(clusterId)}`
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}/clusters/${encodeURIComponent(clusterAttemptId)}/candidates?${query}`,
  )
}

export function previewSelectedCluster(
  projectId: string,
  sessionId: string,
  runId: string,
  clusterAttemptId: string,
  markerAttemptId: string,
  clusterId: string,
): Promise<ClusterPreview> {
  const query = `marker_attempt_id=${encodeURIComponent(markerAttemptId)}&cluster_id=${encodeURIComponent(clusterId)}`
  return requestJson(
    `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}/clusters/${encodeURIComponent(clusterAttemptId)}/summary?${query}`,
  )
}

const annotationsPath = (projectId: string, sessionId: string, runId: string, attemptId: string) =>
  `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(sessionId)}/${encodeURIComponent(runId)}/clusters/${encodeURIComponent(attemptId)}/annotations`

export function fetchClusterAnnotations(
  projectId: string,
  sessionId: string,
  runId: string,
  attemptId: string,
  clusterId?: string,
): Promise<ClusterAnnotationList> {
  const query = clusterId ? `?cluster_id=${encodeURIComponent(clusterId)}` : ''
  return requestJson(`${annotationsPath(projectId, sessionId, runId, attemptId)}${query}`)
}

export function recordClusterAnnotation(
  projectId: string,
  sessionId: string,
  runId: string,
  attemptId: string,
  body: {
    cluster_attempt_id: string
    marker_attempt_id: string
    marker_review_id: string
    cluster_id: string
    kind: 'label' | 'unknown'
    label: string
    reason: string
    evidence_version: string
    revision: number
  },
): Promise<ClusterAnnotationResponse> {
  return requestJson(annotationsPath(projectId, sessionId, runId, attemptId), jsonInit('POST', body))
}

export function registerLocalInput(sessionId: string, path: string): Promise<LocalInputResponse> {
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/local-input`,
    jsonInit('POST', { path }),
  )
}

export function uploadInput(sessionId: string, file: File): Promise<LocalInputResponse> {
  const form = new FormData()
  form.append('file', file)
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/upload`,
    { method: 'POST', body: form },
  )
}

export function fetchMessages(
  sessionId: string,
  restore = false,
): Promise<MessagesResponse> {
  const query = restore ? '?restore=1' : ''
  return requestJson<MessagesResponse>(
    `/api/sessions/${encodeURIComponent(sessionId)}/messages${query}`,
  )
}

export function fetchSidebar(sessionId?: string): Promise<SidebarResponse> {
  const query = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return requestJson(`/api/sidebar${query}`)
}

export function fetchWorkspace(): Promise<WorkspaceResponse> {
  return requestJson('/api/workspace')
}

export function startNewWorkspace(): Promise<WorkspaceResponse> {
  return requestJson('/api/workspace/new', { method: 'POST' })
}

export function login(username: string, password: string): Promise<LoginResponse> {
  return requestJson('/api/auth/login', jsonInit('POST', { username, password }))
}

export function logout(): Promise<{ ok: boolean }> {
  // 登出后换工作区，旧会话的挂起回合已无意义，避免下次进入误发续接。
  return requestJson<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }).then((body) => {
    clearAllPendingTurns()
    return body
  })
}

export function confirmAction(body: ConfirmRequestBody): Promise<{ message: WireMessage }> {
  return requestJson('/api/confirm', jsonInit('POST', body))
}

const qcPath = (sessionId: string, runId: string) =>
  `/api/sessions/${encodeURIComponent(sessionId)}/qc/${encodeURIComponent(runId)}`

export function fetchQc(sessionId: string, runId: string): Promise<QcReviewState> {
  return requestJson(qcPath(sessionId, runId))
}

export function previewQc(sessionId: string, runId: string, params: QcThresholds): Promise<QcReviewState> {
  return requestJson(`${qcPath(sessionId, runId)}/preview`, jsonInit('POST', params))
}

export function approveQc(sessionId: string, runId: string, previewId: string, reason: string): Promise<QcReviewState> {
  return requestJson(`${qcPath(sessionId, runId)}/approve`, jsonInit('POST', { preview_id: previewId, reason }))
}

export function rejectQc(sessionId: string, runId: string, previewId: string, reason: string): Promise<QcReviewState> {
  return requestJson(`${qcPath(sessionId, runId)}/reject`, jsonInit('POST', { preview_id: previewId, reason }))
}

export function filterQc(sessionId: string, runId: string, previewId: string): Promise<QcReviewState> {
  return requestJson(`${qcPath(sessionId, runId)}/filter`, jsonInit('POST', { preview_id: previewId }))
}

const pcaPath = (sessionId: string, runId: string, filterAttemptId: string) =>
  `${qcPath(sessionId, runId)}/pca/${encodeURIComponent(filterAttemptId)}`

export function fetchPca(sessionId: string, runId: string, filterAttemptId: string): Promise<PcaState> {
  return requestJson(pcaPath(sessionId, runId, filterAttemptId))
}

export function executePca(sessionId: string, runId: string, filterAttemptId: string, binding: string, reason: string): Promise<PcaState> {
  return requestJson(pcaPath(sessionId, runId, filterAttemptId), jsonInit('POST', { binding_sha256: binding, reason }))
}

export function pcaDiagnosticPath(sessionId: string, runId: string, filterAttemptId: string, attemptId: string): string {
  return `${pcaPath(sessionId, runId, filterAttemptId)}/${encodeURIComponent(attemptId)}/diagnostic`
}

export function fetchPcaDimensions(sessionId: string, runId: string, filterAttemptId: string, attemptId: string): Promise<PcaDimensionsState> {
  return requestJson(`${pcaPath(sessionId, runId, filterAttemptId)}/${encodeURIComponent(attemptId)}/dimensions`)
}

export function recordPcaDimensions(sessionId: string, runId: string, filterAttemptId: string, attemptId: string, binding: string, revision: number, nDims: number, reason: string): Promise<PcaDimensionsState> {
  return requestJson(`${pcaPath(sessionId, runId, filterAttemptId)}/${encodeURIComponent(attemptId)}/dimensions`, jsonInit('POST', { binding_sha256: binding, revision, n_dims: nDims, reason }))
}

const clusterPath = (sessionId: string, runId: string, filterAttemptId: string, pcaAttemptId: string) =>
  `${qcPath(sessionId, runId)}/clusters/${encodeURIComponent(filterAttemptId)}/${encodeURIComponent(pcaAttemptId)}`

export function fetchClusters(sessionId: string, runId: string, filterAttemptId: string, pcaAttemptId: string): Promise<ClusterState> {
  return requestJson(clusterPath(sessionId, runId, filterAttemptId, pcaAttemptId))
}

export function executeClusters(sessionId: string, runId: string, filterAttemptId: string, pcaAttemptId: string, binding: string, reviewId: string, revision: number, reason: string): Promise<ClusterState> {
  return requestJson(`${clusterPath(sessionId, runId, filterAttemptId, pcaAttemptId)}/execute`, jsonInit('POST', { binding_sha256: binding, dimension_review_id: reviewId, revision, reason }))
}

export function clusterDiagnosticPath(sessionId: string, runId: string, filterAttemptId: string, pcaAttemptId: string, attemptId: string): string {
  return `${clusterPath(sessionId, runId, filterAttemptId, pcaAttemptId)}/${encodeURIComponent(attemptId)}/diagnostic`
}

type MarkerSource = { sessionId: string; runId: string; filterAttemptId: string; pcaAttemptId: string; clusterAttemptId: string }

const acceptancePath = (source: MarkerSource) => `${clusterPath(source.sessionId, source.runId, source.filterAttemptId, source.pcaAttemptId)}/${encodeURIComponent(source.clusterAttemptId)}/review`
const markerPath = (source: MarkerSource) => `${qcPath(source.sessionId, source.runId)}/markers/${encodeURIComponent(source.filterAttemptId)}/${encodeURIComponent(source.pcaAttemptId)}/${encodeURIComponent(source.clusterAttemptId)}`

export function fetchClusterAcceptance(source: MarkerSource): Promise<ClusterAcceptanceState> {
  return requestJson(acceptancePath(source))
}

export function recordClusterAcceptance(source: MarkerSource, binding: string, revision: number, reason: string): Promise<ClusterAcceptanceState> {
  return requestJson(acceptancePath(source), jsonInit('POST', { binding_sha256: binding, revision, accepted: true, reason }))
}

export function recordClusterRejection(source: MarkerSource, binding: string, revision: number, reason: string): Promise<ClusterAcceptanceState> {
  return requestJson(`${clusterPath(source.sessionId, source.runId, source.filterAttemptId, source.pcaAttemptId)}/${encodeURIComponent(source.clusterAttemptId)}/reject`, jsonInit('POST', { binding_sha256: binding, revision, reason }))
}

export function fetchMarkers(source: MarkerSource): Promise<MarkerState> {
  return requestJson(markerPath(source))
}

export function executeMarkers(source: MarkerSource, binding: string, reviewId: string, revision: number, reason: string): Promise<MarkerState> {
  return requestJson(`${markerPath(source)}/execute`, jsonInit('POST', { binding_sha256: binding, cluster_review_id: reviewId, revision, reason }))
}

export function markerDiagnosticPath(source: MarkerSource, attemptId: string): string {
  return `${markerPath(source)}/${encodeURIComponent(attemptId)}/diagnostic`
}

export function fetchMarkerCandidates(source: MarkerSource, attemptId: string, offset: number, clusterId?: string | null): Promise<MarkerPage> {
  const cluster = clusterId == null ? '' : `&cluster_id=${encodeURIComponent(clusterId)}`
  return requestJson(`${markerPath(source)}/${encodeURIComponent(attemptId)}/candidates?offset=${offset}&limit=100${cluster}`)
}

export function reviewMarkers(source: MarkerSource, attemptId: string, decision: 'accepted' | 'rejected', revision: number, reason: string): Promise<MarkerState> {
  return requestJson(`${markerPath(source)}/${encodeURIComponent(attemptId)}/review`, jsonInit('POST', { decision, revision, reason }))
}

export function fetchKnowledgeLibrary(): Promise<KnowledgeLibraryView> {
  return requestJson('/api/knowledge/library')
}

export function importKnowledgeDocument(
  file: File,
  projectId?: string | null,
): Promise<{ document: KnowledgeLibraryView['documents'][number] }> {
  const form = new FormData()
  form.append('file', file)
  if (projectId) form.append('project_id', projectId)
  return requestJson('/api/knowledge/library/import', { method: 'POST', body: form })
}

export function retryKnowledgeDocument(
  docId: string,
): Promise<{ document: KnowledgeLibraryView['documents'][number] }> {
  return requestJson(`/api/knowledge/library/${encodeURIComponent(docId)}/retry`, { method: 'POST' })
}

export function deleteKnowledgeDocument(docId: string): Promise<{ deleted: string }> {
  return requestJson(`/api/knowledge/library/${encodeURIComponent(docId)}`, { method: 'DELETE' })
}

export function clearKnowledgeLibrary(): Promise<{ ok: boolean }> {
  return requestJson('/api/knowledge/library/clear', { method: 'POST' })
}

export function saveKnowledgeAnswer(body: {
  question: string
  answer: string
  citations: { title?: string; evidence_id: string }[]
  project_id?: string | null
}): Promise<{ document: KnowledgeLibraryView['documents'][number] }> {
  return requestJson('/api/knowledge/library/save-answer', jsonInit('POST', body))
}

export function fetchKnowledgeSettings(): Promise<KnowledgeSettingsView> {
  return requestJson('/api/knowledge/settings')
}

export function updateKnowledgeSettings(body: {
  backend: 'local' | 'remote' | 'off'
  remote_url?: string
  token?: string | null
}): Promise<KnowledgeSettingsView> {
  return requestJson('/api/knowledge/settings', jsonInit('PUT', body))
}

export function testKnowledgeRemote(
  remoteUrl: string,
  token: string,
): Promise<{ ok: boolean; reason?: string; message: string }> {
  return requestJson('/api/knowledge/settings/test', jsonInit('POST', { remote_url: remoteUrl, token }))
}

export function fetchLlmSettings(): Promise<LlmSettingsView> {
  return requestJson('/api/llm/settings')
}

export function updateLlmSettings(body: {
  provider: string
  model: string
  base_url: string
  api_key?: string
  reasoning_effort?: string
  disabled_models?: Record<string, string[]>
  onboarded?: boolean
}): Promise<LlmSettingsView> {
  return requestJson('/api/llm/settings', jsonInit('PUT', body))
}

export function testLlmConnection(body: {
  provider: string
  model: string
  base_url: string
  api_key: string
}): Promise<{ ok: boolean; error: string }> {
  return requestJson('/api/llm/test', jsonInit('POST', body))
}

export function clearLlmKey(provider?: string): Promise<LlmSettingsView> {
  return requestJson('/api/llm/clear-key', jsonInit('POST', provider ? { provider } : {}))
}
