/** 竖向分隔条：鼠标拖动与方向键都回调增量，方向由父级决定。 */
import { useRef } from 'react'
import { cn } from '@/lib/utils'

export function Splitter({
  ariaLabel,
  onResize,
  step = 16,
  className,
}: {
  ariaLabel: string
  onResize: (delta: number) => void
  step?: number
  className?: string
}) {
  const lastX = useRef<number | null>(null)

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === 'ArrowLeft') {
          event.preventDefault()
          onResize(-step)
        } else if (event.key === 'ArrowRight') {
          event.preventDefault()
          onResize(step)
        }
      }}
      onPointerDown={(event) => {
        lastX.current = event.clientX
        event.currentTarget.setPointerCapture?.(event.pointerId)
      }}
      onPointerMove={(event) => {
        if (lastX.current === null) return
        const delta = event.clientX - lastX.current
        lastX.current = event.clientX
        if (delta !== 0) onResize(delta)
      }}
      onPointerUp={(event) => {
        lastX.current = null
        event.currentTarget.releasePointerCapture?.(event.pointerId)
      }}
      className={cn(
        'w-1.5 shrink-0 cursor-col-resize bg-border/60 outline-none transition-colors hover:bg-primary/40 focus-visible:ring-2 focus-visible:ring-primary',
        className,
      )}
    />
  )
}
