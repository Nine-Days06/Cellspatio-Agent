/** 阶段脊柱：只显示后端聚合状态，不在前端推断阶段。 */
import { cn } from '@/lib/utils'
import type { StageEntry, StageStatus } from '@/lib/types'
import type { CSSProperties } from 'react'

const STATUS_LABEL: Record<StageStatus, string> = {
  unknown: '未知',
  pending: '未开始',
  blocked: '受阻',
  running: '运行中',
  review: '待审',
  done: '完成',
  failed: '失败',
}

const STATUS_COLOR: Record<StageStatus, string> = {
  unknown: 'bg-muted-foreground/35',
  pending: 'bg-muted-foreground/35',
  blocked: 'bg-muted-foreground/35',
  running: 'bg-[color:var(--review)] animate-pulse',
  review: 'bg-[color:var(--review)]',
  done: 'bg-primary',
  failed: 'bg-destructive',
}

function shortTime(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

export function StageSpine({
  stages,
  loading,
  selected,
  onSelect,
  style,
}: {
  stages: StageEntry[]
  loading: boolean
  selected: string | null
  onSelect: (stage: StageEntry) => void
  style?: CSSProperties
}) {
  return (
    <div
      role="group"
      aria-label="分析阶段"
      style={style}
      className="hidden w-12 shrink-0 flex-col border-r border-border bg-background px-1 py-3 md:flex xl:w-[176px] xl:px-2"
    >
      <p className="px-2 pb-2 text-[10.5px] text-muted-foreground max-xl:hidden">阶段</p>
      {loading && (
        <div className="space-y-2 px-2" role="status" aria-label="读取阶段状态">
          {[0, 1, 2, 3, 4, 5].map((index) => (
            <div key={index} className="h-8 animate-pulse rounded-[4px] bg-muted" />
          ))}
        </div>
      )}
      {!loading && stages.length === 0 && (
        <p className="px-2 py-3 text-xs text-muted-foreground">还没有可显示的分析阶段。</p>
      )}
      <ol className="space-y-0.5">
        {stages.map((stage, index) => {
          const active = stage.id === selected
          return (
            <li key={stage.id}>
              <button
                type="button"
                aria-current={active ? 'step' : undefined}
                aria-label={`${stage.label}：${STATUS_LABEL[stage.status]}`}
                onClick={() => onSelect(stage)}
                className={cn(
                  'flex w-full items-center justify-center gap-1 rounded-[4px] px-1 py-2 text-left xl:items-start xl:justify-start xl:gap-2 xl:px-2',
                  active ? 'bg-accent text-accent-foreground' : 'text-muted-foreground hover:bg-muted',
                )}
              >
                <span className="mt-1 w-3 shrink-0 text-right font-mono text-[10px] tabular-nums">
                  {index + 1}
                </span>
                <span
                  aria-hidden="true"
                  className={cn(
                    'mt-1.5 size-1.5 shrink-0 rounded-full xl:hidden',
                    STATUS_COLOR[stage.status],
                  )}
                />
                <span className="hidden min-w-0 flex-1 xl:block">
                  <span className="flex items-center gap-1.5">
                    <span
                      aria-hidden="true"
                      className={cn('size-1.5 shrink-0 rounded-full', STATUS_COLOR[stage.status])}
                    />
                    <span className="truncate text-[12px] text-foreground">{stage.label}</span>
                  </span>
                  <span className="mt-0.5 flex items-center gap-1 text-[10px]">
                    {STATUS_LABEL[stage.status]}
                    {stage.updated_at && <span className="ml-1">{shortTime(stage.updated_at)}</span>}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
