import { useEffect, useState } from 'react'
import { FileImage, FileText } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { fetchProjectRunArtifact } from '@/lib/api'
import type { RunArtifact } from '@/lib/types'

export function bytesText(value: number | null): string {
  if (value === null) return '大小未记录'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(1)} MB`
}

export function timeText(value: string | null): string {
  if (!value) return '时间未记录'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

/** 经校验产物按需读取；只展示后端已核验的内容，不触发重生成。 */
export function RunArtifactViewer({
  projectId,
  sessionId,
  runId,
  stage,
  attemptId,
  artifact,
}: {
  projectId: string
  sessionId: string
  runId: string
  stage: string
  attemptId: string
  artifact: RunArtifact
}) {
  const [preview, setPreview] = useState<{ url?: string; text?: string } | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(
    () => () => {
      if (preview?.url) URL.revokeObjectURL(preview.url)
    },
    [preview],
  )

  async function open() {
    setLoading(true)
    setError('')
    try {
      const response = await fetchProjectRunArtifact(
        projectId,
        sessionId,
        runId,
        stage,
        attemptId,
        artifact.name,
      )
      const blob = await response.blob()
      setPreview(
        artifact.kind === 'image'
          ? { url: URL.createObjectURL(blob) }
          : { text: await blob.text() },
      )
    } catch (err) {
      setPreview(null)
      setError(err instanceof Error ? err.message : '产物无法校验，不能用于复核')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="text-xs">
      <div className="flex flex-wrap items-center gap-2">
        {artifact.kind === 'image' ? (
          <FileImage className="size-3.5" aria-hidden="true" />
        ) : (
          <FileText className="size-3.5" aria-hidden="true" />
        )}
        <span className="font-mono">{artifact.name}</span>
        <span className="text-muted-foreground">
          {artifact.registered ? bytesText(artifact.bytes) : '未登记/缺失'}
        </span>
        <Button
          size="xs"
          variant="outline"
          onClick={() => void open()}
          disabled={loading || !artifact.registered}
        >
          {loading ? '校验中…' : '按需打开'}
        </Button>
      </div>
      {error ? (
        <p role="alert" className="mt-2 text-[color:var(--review)]">
          {error}；该产物不能用于复核，系统不会自动修复或重生成。
        </p>
      ) : null}
      {!artifact.registered ? (
        <p className="mt-2 text-[color:var(--review)]">
          未登记产物，不能用于复核；系统不会自动修复或重生成。
        </p>
      ) : null}
      {preview?.url ? (
        <img
          src={preview.url}
          alt={`${artifact.name} 经校验预览`}
          className="mt-2 max-h-96 max-w-full rounded border border-border bg-white"
        />
      ) : null}
      {preview?.text !== undefined ? (
        <pre className="mt-2 max-h-72 overflow-auto rounded bg-muted/40 p-2 text-[11px]">
          {preview.text}
        </pre>
      ) : null}
    </div>
  )
}
