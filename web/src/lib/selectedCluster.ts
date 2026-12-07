import type {
  ClusterContextSelection,
  ClusterPreview,
  SelectedClusterBinding,
} from '@/lib/types'

const IDENTITY_FIELDS = [
  'project_id',
  'session_id',
  'run_id',
  'cluster_attempt_id',
  'marker_attempt_id',
  'cluster_id',
  'review_id',
] as const

export function isSelectedClusterBinding(value: unknown): value is SelectedClusterBinding {
  if (!value || typeof value !== 'object') return false
  const record = value as Record<string, unknown>
  return (
    IDENTITY_FIELDS.every((key) => typeof record[key] === 'string' && record[key] !== '') &&
    typeof record.version === 'string' &&
    record.version !== ''
  )
}

export function clusterSelectionFromPreview(preview: ClusterPreview): ClusterContextSelection {
  return {
    ...preview.identity,
    version: preview.version,
    recipient: preview.recipient,
  }
}

export function runSearchFromBinding(binding: SelectedClusterBinding): string {
  return new URLSearchParams({
    project: binding.project_id,
    session: binding.session_id,
    run: binding.run_id,
    cluster_attempt: binding.cluster_attempt_id,
    marker_attempt: binding.marker_attempt_id,
    cluster_id: binding.cluster_id,
  }).toString()
}

export function retrievalScopeLabel(backend: string | null | undefined): string {
  if (backend === 'local') return '本轮只检索本机资料库；不会访问远程知识库。'
  if (backend === 'remote') return '本轮检索不可用：当前设置为远程知识库，引用所选簇时不会向远程发送查询。'
  if (backend === 'server') return '本轮检索不可用：当前设置为服务端知识库，引用所选簇时不会发起检索。'
  if (backend === 'off') return '本轮检索不可用：知识库已关闭。'
  return '本轮检索状态未知；引用所选簇时不会向远程发送查询。'
}

export function shortId(value: string, length = 8): string {
  return value.length > length ? value.slice(0, length) : value
}
