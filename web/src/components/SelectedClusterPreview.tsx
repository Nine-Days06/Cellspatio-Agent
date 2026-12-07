import { X } from 'lucide-react'
import { retrievalScopeLabel, shortId } from '@/lib/selectedCluster'
import type { ClusterPreview } from '@/lib/types'

function SourceRows({ preview }: { preview: ClusterPreview }) {
  const { identity, recipient } = preview
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-1 text-muted-foreground">
      <dt>运行</dt>
      <dd className="break-all text-foreground">{identity.run_id}</dd>
      <dt>聚类尝试</dt>
      <dd className="break-all text-foreground">{identity.cluster_attempt_id}</dd>
      <dt>marker 尝试</dt>
      <dd className="break-all text-foreground">{identity.marker_attempt_id}</dd>
      <dt>聚类簇</dt>
      <dd className="break-all text-foreground">{identity.cluster_id}</dd>
      <dt>接收方</dt>
      <dd className="break-all text-foreground">
        {recipient.provider || '未配置'} / {recipient.model || '未选择模型'}
        {recipient.endpoint_label ? ` · ${recipient.endpoint_label}` : ''}
      </dd>
    </dl>
  )
}

export function SelectedClusterPreview({
  preview,
  retrievalBackend,
  onConfirm,
  onCancel,
}: {
  preview: ClusterPreview
  retrievalBackend: string | null
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <div
      role="region"
      aria-label="所选簇资料预览"
      className="mt-2 rounded-md border border-border bg-card p-3 text-xs"
    >
      <p className="font-medium text-foreground">本轮将发送的单簇资料</p>
      <div className="mt-2">
        <SourceRows preview={preview} />
      </div>
      <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words rounded bg-muted/40 p-2 text-foreground">
        {preview.summary}
      </pre>
      <p className="mt-2 text-muted-foreground">{retrievalScopeLabel(retrievalBackend)}</p>
      <p className="mt-1 text-muted-foreground">
        版本 {shortId(preview.version, 12)}。确认后只装入原会话，仍需你亲自提问才会发送。
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onConfirm}
          className="min-h-11 rounded-lg bg-primary px-3 py-2 text-primary-foreground hover:bg-primary/90"
        >
          进入原会话讨论
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="min-h-11 rounded-lg border border-border px-3 py-2 hover:bg-muted"
        >
          取消
        </button>
      </div>
    </div>
  )
}

export function SelectedClusterAttachment({
  preview,
  retrievalBackend,
  onRemove,
}: {
  preview: ClusterPreview
  retrievalBackend: string | null
  onRemove: () => void
}) {
  return (
    <div className="mb-2 rounded-lg border border-border bg-muted/40 p-2 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="font-medium text-foreground">
          已装入所选簇资料 · 簇 {preview.identity.cluster_id}
        </p>
        <button
          type="button"
          onClick={onRemove}
          aria-label="移除所选簇资料"
          className="inline-flex size-11 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <X className="size-3" aria-hidden="true" />
        </button>
      </div>
      <div className="mt-1">
        <SourceRows preview={preview} />
      </div>
      <p className="mt-1 text-muted-foreground">{retrievalScopeLabel(retrievalBackend)}</p>
      <p className="mt-1 text-muted-foreground">本轮需要保持只读方法讨论；发送一次后自动移除。</p>
      <details className="mt-1">
        <summary className="cursor-pointer text-muted-foreground">查看本轮将发送的摘要</summary>
        <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded bg-background/70 p-2 text-foreground">
          {preview.summary}
        </pre>
      </details>
    </div>
  )
}

export type { ClusterPreview }
