import type { ClusterPreview } from '@/lib/types'

interface StagedClusterPreview {
  sessionId: string
  preview: ClusterPreview
  retrievalBackend: string | null
}

let staged: StagedClusterPreview | null = null

/** 跨路由交接只放内存：摘要不写 URL、localStorage，也不落聊天历史。 */
export function stageClusterPreview(
  sessionId: string,
  preview: ClusterPreview,
  retrievalBackend: string | null,
): void {
  staged = { sessionId, preview, retrievalBackend }
}

export function takeClusterPreview(sessionId: string): StagedClusterPreview | null {
  if (!staged || staged.sessionId !== sessionId) return null
  const value = staged
  staged = null
  return value
}

export function pendingClusterPreviewSession(): string | null {
  return staged?.sessionId ?? null
}

export function clearClusterPreview(): void {
  staged = null
}
