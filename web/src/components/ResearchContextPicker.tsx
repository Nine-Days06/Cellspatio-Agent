import { useEffect, useRef, useState } from 'react'
import { previewProjectBackground } from '@/lib/api'
import { useProjectBackground } from '@/lib/queries'
import { RESEARCH_FIELDS, type ResearchField } from '@/lib/researchContext'
import type { ResearchContextPreview } from '@/lib/types'

interface Props {
  projectId: string | null
  sessionId: string | null
  onPreview?: (preview: ResearchContextPreview | null) => void
  onSelectionChange?: (hasSelection: boolean) => void
}

/** 输入区的研究背景选择与预览；关闭或切换会话即清空，不跟到下一轮。 */
export function ResearchContextPicker({
  projectId,
  sessionId,
  onPreview,
  onSelectionChange,
}: Props) {
  const [open, setOpen] = useState(false)
  const [selected, setSelected] = useState<ResearchField[]>([])
  const [preview, setPreview] = useState<ResearchContextPreview | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const previewRequest = useRef(0)
  const backgroundQuery = useProjectBackground(projectId, open)
  const background = backgroundQuery.data?.background ?? null
  const loading = backgroundQuery.isFetching

  const reset = () => {
    previewRequest.current += 1
    setOpen(false)
    setSelected([])
    setPreview(null)
    setPreviewing(false)
    setError(null)
    onPreview?.(null)
  }

  // 切换项目或会话：身份变了就不保留旧选择与旧预览。
  useEffect(reset, [projectId, sessionId, onPreview, onSelectionChange])
  // 卸载（含发送后 key 重挂载）同样让在途请求失效，避免回填已清空的选择。
  useEffect(() => () => void (previewRequest.current += 1), [])

  function toggleOpen() {
    if (open) {
      reset()
      return
    }
    setOpen(true)
    if (!projectId) {
      setSelected([])
      setPreview(null)
      return
    }
    setError(null)
    setPreview(null)
  }

  useEffect(() => {
    if (backgroundQuery.error) {
      setError(
        backgroundQuery.error instanceof Error ? backgroundQuery.error.message : '读取研究背景失败',
      )
    }
  }, [backgroundQuery.error])

  useEffect(() => {
    onSelectionChange?.(selected.length > 0)
  }, [selected, onSelectionChange])

  useEffect(() => {
    if (!background) return
    setSelected((previous) => previous.filter((key) => background[key]))
    setPreview(null)
    onPreview?.(null)
  }, [background?.version, onPreview])

  if (!sessionId) return null

  function toggleField(key: ResearchField) {
    previewRequest.current += 1
    setPreviewing(false)
    setPreview(null)
    onPreview?.(null)
    setSelected((previous) =>
      previous.includes(key) ? previous.filter((name) => name !== key) : [...previous, key],
    )
  }

  async function handlePreview() {
    const request = ++previewRequest.current
    setPreviewing(true)
    setError(null)
    try {
      const value = await previewProjectBackground(projectId!, selected)
      if (request !== previewRequest.current) return
      setPreview(value)
      onPreview?.(value)
    } catch (err) {
      if (request !== previewRequest.current) return
      setPreview(null)
      onPreview?.(null)
      setError(err instanceof Error ? err.message : '预览失败')
    } finally {
      if (request === previewRequest.current) setPreviewing(false)
    }
  }

  const recipient = preview
    ? `${preview.recipient.provider || '未配置'} / ${preview.recipient.model || '未选择模型'}`
    : ''

  return (
    <div className="mb-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={toggleOpen}
        className="min-h-11 rounded-lg border border-border px-3 text-xs text-muted-foreground hover:bg-muted"
      >
        {open ? '收起研究背景' : '研究背景'}
        {selected.length > 0 && <span className="ml-1 text-foreground">已选 {selected.length}</span>}
      </button>
      {open && (
        <div className="mt-2 rounded-lg border border-border bg-muted/40 p-3 text-xs">
          {!projectId && (
            <p className="text-muted-foreground">
              当前会话不属于任何项目。先在侧栏把会话移动到项目并保存研究背景，才能按轮引用。
            </p>
          )}
          {projectId && (
            <p className="text-muted-foreground">
              选择本轮要引用的字段；只把选中的内容作为资料附加，不写入聊天历史。
            </p>
          )}
          {loading && <p className="mt-2 text-muted-foreground">正在读取…</p>}
          {background && (
            <p className="mt-1 text-muted-foreground">当前版本 {background.version}</p>
          )}
          {background && (
            <div className="mt-2 flex flex-col gap-1">
              {RESEARCH_FIELDS.map(({ key, label }) => {
                const value = background[key]
                return (
                  <label
                    key={key}
                    className="flex items-start gap-2 rounded-md px-1 py-1 hover:bg-muted"
                  >
                    <input
                      type="checkbox"
                      className="mt-0.5 size-4"
                      aria-label={`引用${label}`}
                      checked={selected.includes(key)}
                      disabled={!value}
                      onChange={() => toggleField(key)}
                    />
                    <span className="min-w-0">
                      <span className="font-medium text-foreground">{label}</span>
                      <span className="ml-1 break-words text-muted-foreground">
                        {value || '未填写'}
                      </span>
                    </span>
                  </label>
                )
              })}
            </div>
          )}
          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              disabled={!background || previewing}
              onClick={() => void handlePreview()}
              className="min-h-11 rounded-lg border border-border bg-card px-3 hover:bg-muted disabled:opacity-50"
            >
              {previewing ? '生成预览…' : '预览本轮引用'}
            </button>
            {selected.length === 0 && <span className="text-muted-foreground">本轮不附加</span>}
          </div>
          {error && <p className="mt-2 text-destructive">{error}</p>}
          {preview && (
            <div className="mt-2 rounded-md border border-border bg-card p-2">
              <p className="text-muted-foreground">
                发送给：{recipient}（版本 {preview.version}）
              </p>
              {preview.text ? (
                <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap text-foreground">
                  {preview.text}
                </pre>
              ) : (
                <p className="mt-2 text-muted-foreground">本轮不附加研究背景。</p>
              )}
              <p className="mt-2 text-muted-foreground">将作为本轮用户资料发送，不进入历史记录。</p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
