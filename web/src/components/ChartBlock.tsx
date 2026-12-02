import { useEffect, useMemo, useRef, useState } from 'react'
import type { ChartItem } from '@/lib/types'
import { AnalysisImage } from '@/components/AnalysisImage'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

/** Plotly figure：{data, layout} 对象形态或裸 trace 数组（JSON.parse 结果）。 */
type Figure = { data?: unknown[]; layout?: Record<string, unknown> }

const PARSE_FAILED = '图表解析失败'
const RENDER_FAILED = '图表渲染失败'
const EMPTY_DATA = '没有可绘制的数据；请先完成上游分析或重试。'

/** 后端 image_b64 是裸 base64（session_store.py:65）；兼容已带 data: 前缀的输入。 */
function toImageSrc(imageB64: string): string {
  return imageB64.startsWith('data:') ? imageB64 : `data:image/png;base64,${imageB64}`
}

function titleText(value: unknown): string {
  if (typeof value === 'string') return value
  if (value && typeof value === 'object' && 'text' in value) {
    const text = (value as { text?: unknown }).text
    return typeof text === 'string' ? text : ''
  }
  return ''
}

function axisTitle(layout: Record<string, unknown>, key: 'xaxis' | 'yaxis'): string {
  const axis = layout[key]
  return axis && typeof axis === 'object' ? titleText((axis as { title?: unknown }).title) : ''
}

function PlotlyView({
  figureJson,
  className,
  onRenderError,
  onRendered,
  testId,
}: {
  figureJson: string
  className: string
  onRenderError?: (message: string) => void
  onRendered?: () => void
  testId: string
}) {
  const hostRef = useRef<HTMLDivElement>(null)
  const errorRef = useRef(onRenderError)
  const renderedRef = useRef(onRendered)
  errorRef.current = onRenderError
  renderedRef.current = onRendered

  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    let figure: Figure | unknown[]
    try {
      figure = JSON.parse(figureJson) as Figure | unknown[]
    } catch {
      errorRef.current?.(PARSE_FAILED)
      return
    }
    const data = Array.isArray(figure) ? figure : (figure?.data ?? [])
    const layout = Array.isArray(figure) ? {} : (figure?.layout ?? {})
    let cancelled = false
    void (async () => {
      try {
        const Plotly = (await import('plotly.js-dist-min')).default
        await Plotly.newPlot(host, data, layout, {
          responsive: true,
          displaylogo: false,
          margin: { t: 32 },
        })
        if (!cancelled) renderedRef.current?.()
      } catch {
        if (!cancelled) errorRef.current?.(RENDER_FAILED)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [figureJson])

  return <div ref={hostRef} data-testid={testId} className={className} />
}

export function ChartBlock({ item }: { item: ChartItem }) {
  const hostRef = useRef<HTMLDivElement>(null)
  const [inView, setInView] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const parsed = useMemo(() => {
    if (item.type !== 'plotly') return null
    try {
      const figure = JSON.parse(item.figure_json) as Figure | unknown[]
      const data = Array.isArray(figure) ? figure : (figure?.data ?? [])
      const layout = Array.isArray(figure) ? {} : (figure?.layout ?? {})
      const title = titleText(layout.title)
      const axes = [
        axisTitle(layout as Record<string, unknown>, 'xaxis'),
        axisTitle(layout as Record<string, unknown>, 'yaxis'),
      ]
        .filter(Boolean)
        .join(' / ')
      return { dataLength: data.length, title, axes, parseError: false }
    } catch {
      return { dataLength: 0, title: '', axes: '', parseError: true }
    }
  }, [item])

  useEffect(() => {
    setError(parsed?.parseError ? PARSE_FAILED : null)
  }, [parsed])

  // Plotly 懒加载第一步：进入视口（rootMargin 200px）才允许挂载
  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    if (!('IntersectionObserver' in window)) {
      setInView(true)
      return
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setInView(true)
          observer.disconnect()
        }
      },
      { rootMargin: '200px 0px' },
    )
    observer.observe(host)
    return () => observer.disconnect()
  }, [])

  if (item.type === 'image') {
    return (
      <div className="relative flex min-h-72 w-full items-center justify-center rounded-lg border border-border bg-white">
        <AnalysisImage
          testId="chart-image"
          src={toImageSrc(item.image_b64)}
          alt="分析图表"
        />
        <a
          href={toImageSrc(item.image_b64)}
          download="chart.png"
          className="absolute right-2 top-2 rounded border border-border bg-card px-2 py-1 text-xs hover:bg-muted"
        >
          导出 PNG
        </a>
      </div>
    )
  }

  const title = parsed?.title || '分析图表'
  return (
    <figure className="w-full overflow-hidden rounded-lg border border-border bg-card">
      <figcaption className="flex items-start justify-between gap-2 border-b border-border px-3 py-2">
        <div className="min-w-0">
          <div className="truncate text-xs font-medium">{title}</div>
          {parsed?.axes && (
            <div className="truncate text-[11px] text-muted-foreground">{parsed.axes}</div>
          )}
        </div>
        <Dialog>
          <DialogTrigger render={<Button variant="outline" className="min-h-8 shrink-0 text-xs" />}>
            放大查看
          </DialogTrigger>
          <DialogContent className="h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] sm:max-w-[calc(100%-2rem)]">
            <DialogTitle className="text-sm">{title}</DialogTitle>
            <DialogDescription className="text-xs">{parsed?.axes || '保持交互图表，可按 Esc 关闭。'}</DialogDescription>
            <div className="min-h-0 flex-1 overflow-hidden rounded-md border border-border">
              <PlotlyView figureJson={item.figure_json} testId="chart-plotly-large" className="h-full w-full" />
            </div>
            <DialogClose render={<Button variant="outline" className="min-h-9 self-start" />}>关闭图表</DialogClose>
          </DialogContent>
        </Dialog>
      </figcaption>
      <div ref={hostRef} className="relative h-72 w-full">
        {inView ? (
          <PlotlyView
            key={attempt}
            figureJson={item.figure_json}
            testId="chart-plotly"
            className="h-full w-full"
            onRenderError={setError}
            onRendered={() => setError(null)}
          />
        ) : (
          <div data-testid="chart-plotly" className="h-full w-full" aria-hidden="true" />
        )}
        {!inView && (
          <div className="absolute inset-0 flex items-center justify-center bg-muted/40 text-xs text-muted-foreground">
            图表加载中…
          </div>
        )}
        {error && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-card p-4 text-xs">
            <p role="alert" className="text-destructive">{error}</p>
            <Button variant="outline" className="min-h-8" onClick={() => { setError(null); setAttempt((value) => value + 1) }}>
              重试图表
            </Button>
          </div>
        )}
        {!error && parsed?.dataLength === 0 && (
          <p className="absolute bottom-2 left-3 right-3 text-xs text-muted-foreground">{EMPTY_DATA}</p>
        )}
      </div>
    </figure>
  )
}
