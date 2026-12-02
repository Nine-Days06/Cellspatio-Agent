/** 行内重命名输入：Enter 提交、Esc 取消，提交失败回滚原文并提示。 */
import { useEffect, useRef, useState } from 'react'
import { cn } from '@/lib/utils'

export function InlineRename({
  value,
  onSubmit,
  onCancel,
  ariaLabel,
  className,
}: {
  value: string
  onSubmit: (next: string) => Promise<void> | void
  onCancel: () => void
  ariaLabel: string
  className?: string
}) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const finished = useRef(false)

  useEffect(() => {
    inputRef.current?.focus()
    inputRef.current?.select()
  }, [])

  async function commit(): Promise<void> {
    if (finished.current || pending) return
    const next = draft.trim()
    if (!next) {
      setError('名称不能为空')
      return
    }
    if (next === value) {
      finished.current = true
      onCancel()
      return
    }
    setPending(true)
    setError(null)
    try {
      await onSubmit(next)
      finished.current = true
    } catch (err) {
      setDraft(value)
      setError(err instanceof Error ? err.message : '重命名失败')
      setPending(false)
      inputRef.current?.focus()
    }
  }

  return (
    <div className={cn('flex min-w-0 flex-col gap-1', className)}>
      <input
        ref={inputRef}
        name="inline-rename"
        autoComplete="off"
        aria-label={ariaLabel}
        value={draft}
        disabled={pending}
        onChange={(event) => {
          setDraft(event.target.value)
          setError(null)
        }}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault()
            void commit()
          } else if (event.key === 'Escape') {
            event.preventDefault()
            finished.current = true
            onCancel()
          }
        }}
        onBlur={() => {
          if (!finished.current) void commit()
        }}
        className="h-8 w-full min-w-0 rounded-[4px] border border-border bg-background px-2 text-[12px] text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
      />
      {error && (
        <p role="alert" className="text-[11px] text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
