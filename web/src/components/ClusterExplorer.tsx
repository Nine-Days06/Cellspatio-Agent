import { useEffect, useMemo, useRef, useState } from 'react'
import { fetchMarkers, fetchProjectRunArtifact, fetchProjectRunUmap } from '@/lib/api'
import { MarkerTable } from '@/components/MarkerReview'
import type { MarkerSource } from '@/components/MarkerReview'
import type { MarkerState, ProjectRunUmap, RunAttempt } from '@/lib/types'
import { cn } from '@/lib/utils'
import { stageActivity } from '@/lib/stageActivity'

const ATTEMPT_LABEL: Record<string, string> = {
  pending: '未开始',
  completed: '完成',
  succeeded: '完成',
  failed: '失败',
  interrupted: '已中断',
  running: '运行中',
}

function attemptLabel(status: string): string {
  return ATTEMPT_LABEL[status] ?? status
}

function percent(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

type UmapState =
  | { phase: 'loading' }
  | { phase: 'error'; message: string }
  | { phase: 'ready'; data: ProjectRunUmap }

/** 坐标与簇大小只来自经校验的聚类尝试；切换 attempt 丢弃旧响应。 */
function useUmap(projectId: string, sessionId: string, runId: string, attemptId: string | null): UmapState {
  const [state, setState] = useState<{ attemptId: string | null; value: UmapState }>({
    attemptId: null,
    value: { phase: 'loading' },
  })
  useEffect(() => {
    if (!attemptId) {
      setState({ attemptId: null, value: { phase: 'error', message: '没有已完成的聚类尝试' } })
      return
    }
    let ignore = false
    setState({ attemptId, value: { phase: 'loading' } })
    fetchProjectRunUmap(projectId, sessionId, runId, attemptId)
      .then((data) => {
        if (!ignore) setState({ attemptId, value: { phase: 'ready', data } })
      })
      .catch((err: Error) => {
        if (!ignore) setState({ attemptId, value: { phase: 'error', message: err.message } })
      })
    return () => {
      ignore = true
    }
  }, [projectId, sessionId, runId, attemptId])
  // 新 attempt 的首帧不能沿用上一尝试的数据或错误。
  return state.attemptId === attemptId ? state.value : { phase: 'loading' }
}

const COLORS = ['#2563eb', '#db2777', '#16a34a', '#f59e0b', '#7c3aed', '#0891b2', '#dc2626', '#65a30d']

function UmapPlot({
  data,
  selected,
  onSelect,
  onError,
}: {
  data: ProjectRunUmap
  selected: string | null
  onSelect: (clusterId: string) => void
  onError: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const plot = useRef<{ on: (event: string, handler: (event: { points?: { customdata?: unknown }[] }) => void) => void; purge: () => void } | null>(null)
  const plotly = useRef<{
    react: (root: HTMLElement, data: unknown[], layout?: Record<string, unknown>) => Promise<unknown>
  } | null>(null)
  const selectRef = useRef(onSelect)
  const errorRef = useRef(onError)
  const tracesRef = useRef<unknown[]>([])
  selectRef.current = onSelect
  errorRef.current = onError

  const points = data.points ?? []
  const groups = useMemo(() => {
    const map = new Map<string, { x: number[]; y: number[]; ids: string[] }>()
    for (const point of points) {
      const group = map.get(point.cluster_id) ?? { x: [], y: [], ids: [] }
      group.x.push(point.x)
      group.y.push(point.y)
      group.ids.push(point.cluster_id)
      map.set(point.cluster_id, group)
    }
    return [...map.entries()].sort(([left], [right]) => left.localeCompare(right, undefined, { numeric: true }))
  }, [points])

  const traces = useMemo(
    () =>
      groups.map(([clusterId, group], index) => ({
        type: 'scatter',
        mode: 'markers',
        name: `簇 ${clusterId}`,
        x: group.x,
        y: group.y,
        customdata: group.ids,
        marker: {
          size: 6,
          color: COLORS[index % COLORS.length],
          opacity: selected === null || selected === clusterId ? 0.9 : 0.12,
        },
        hovertemplate: '簇 %{customdata}<extra></extra>',
      })),
    [groups, selected],
  )
  tracesRef.current = traces

  useEffect(() => {
    let cancelled = false
    async function draw() {
      const Plotly = (await import('plotly.js-dist-min')).default
      if (cancelled || !host.current) return
      const element = await Plotly.newPlot(
        host.current,
        tracesRef.current,
        {
          margin: { t: 8, r: 8, b: 8, l: 8 },
          showlegend: true,
          dragmode: 'pan',
          xaxis: { visible: false },
          yaxis: { visible: false },
        },
        { responsive: true, displaylogo: false },
      )
      if (cancelled) {
        element.purge()
        return
      }
      plotly.current = Plotly
      plot.current = element
      element.on('click', (event: { points?: { customdata?: unknown }[] }) => {
        const value = event.points?.[0]?.customdata
        if (typeof value === 'string') selectRef.current(value)
      })
    }
    void draw().catch(() => {
      if (!cancelled) errorRef.current()
    })
    return () => {
      cancelled = true
      plot.current?.purge()
      plot.current = null
      plotly.current = null
    }
  }, [])

  // 选簇只更新透明度，保留缩放与平移状态。
  useEffect(() => {
    const target = plot.current
    const Plotly = plotly.current
    if (!target || !Plotly || !host.current) return
    void Plotly.react(host.current, traces).catch(() => errorRef.current())
  }, [traces])

  return <div ref={host} data-testid="umap-plot" className="h-80 w-full" />
}

function StaticFallback({
  projectId,
  sessionId,
  runId,
  attemptId,
}: {
  projectId: string
  sessionId: string
  runId: string
  attemptId: string
}) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const requestRef = useRef(0)
  useEffect(() => {
    setUrl('')
    setError('')
    setLoading(false)
    requestRef.current += 1
  }, [attemptId])
  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url)
  }, [url])
  return (
    <div className="space-y-2 text-xs">
      <button
        type="button"
        className="rounded border border-border px-2 py-1 hover:bg-muted disabled:opacity-50"
        disabled={loading}
        onClick={() => {
          const request = ++requestRef.current
          setError('')
          setLoading(true)
          void fetchProjectRunArtifact(projectId, sessionId, runId, 'cluster', attemptId, 'umap_clusters.png')
            .then((response) => response.blob())
            .then((blob) => {
              if (request !== requestRef.current) return
              setUrl(URL.createObjectURL(blob))
            })
            .catch((err: Error) => {
              if (request === requestRef.current) setError(err.message)
            })
            .finally(() => {
              if (request === requestRef.current) setLoading(false)
            })
        }}
      >
        打开静态诊断图
      </button>
      {error ? <p role="alert">静态诊断图不可用：{error}</p> : null}
      {url ? <img src={url} alt="聚类静态诊断图" className="max-h-96 w-full object-contain" /> : null}
    </div>
  )
}

type Decision = 'accepted' | 'rejected' | 'invalidated' | 'blocked' | null

function ReviewRow({ label, status, decision, reason }: { label: string; status: string; decision: Decision; reason: string | null }) {
  return (
    <p className="text-xs text-muted-foreground">
      {label}执行：{attemptLabel(status)} · 复核：
      {decision === 'blocked' ? (
        <span>运行中，暂不能复核</span>
      ) : decision === 'invalidated' ? (
        <span className="text-[color:var(--review)]">历史失效{reason ? `（${reason}）` : ''}</span>
      ) : decision ? (
        <span className={reason ? 'text-[color:var(--review)]' : 'text-foreground'}>
          {decision === 'accepted' ? '接受' : '拒绝'}
          （当前）
        </span>
      ) : (
        '无人工记录'
      )}
    </p>
  )
}

function MarkerPanel({
  source,
  clusterId,
  clusterAttempt,
  running,
}: {
  source: MarkerSource
  clusterId: string
  clusterAttempt: RunAttempt
  running: boolean
}) {
  const [state, setState] = useState<MarkerState | null>(null)
  const [error, setError] = useState('')
  const [attemptId, setAttemptId] = useState<string | null>(null)
  useEffect(() => {
    let ignore = false
    setState(null)
    setError('')
    setAttemptId(null)
    fetchMarkers(source)
      .then((next) => {
        if (ignore) return
        setState(next)
        setAttemptId(next.attempts.at(-1)?.attempt_id ?? null)
      })
      .catch((err: Error) => {
        if (!ignore) setError(err.message)
      })
    return () => {
      ignore = true
    }
  }, [source.sessionId, source.runId, source.filterAttemptId, source.pcaAttemptId, source.clusterAttemptId])

  if (error) return <p role="alert" className="text-xs text-[color:var(--review)]">{error}</p>
  if (!state) return <p className="text-xs text-muted-foreground">读取 marker 状态…</p>

  const selected = state.attempts.find((item) => item.attempt_id === attemptId) ?? null
  const latest = state.cluster_review.latest_decision
  const busy = running || stageActivity({ attempts: state.attempts, executing: false }).running
  const clusterDecision: Decision = latest
    ? latest.invalidated_reason
      ? busy
        ? 'blocked'
        : 'invalidated'
      : latest.decision
    : null
  const markerDecision: Decision = selected?.review
    ? selected.review.invalidated_reason
      ? busy
        ? 'blocked'
        : 'invalidated'
      : selected.review.decision
    : null

  return (
    <div className="space-y-2 border-t border-border pt-2">
      <p className="text-xs font-medium">簇 {clusterId} · marker</p>
      <ReviewRow
        label="聚类"
        status={clusterAttempt.status}
        decision={clusterDecision}
        reason={clusterDecision === 'invalidated' ? latest?.invalidated_reason ?? null : null}
      />
      {state.blocked.length > 0 ? (
        <p className="text-xs text-[color:var(--review)]">{state.blocked.join('；')}</p>
      ) : null}
      {state.attempts.length === 0 ? (
        <>
          <ReviewRow label="marker" status="pending" decision={null} reason={null} />
          <p className="text-xs text-muted-foreground">
            该聚类尝试尚未计算 marker；只读视图不会自动运行。
          </p>
        </>
      ) : (
        <>
          <div className="flex flex-wrap gap-1">
            {state.attempts.map((item) => (
              <button
                key={item.attempt_id}
                type="button"
                aria-pressed={item.attempt_id === attemptId}
                onClick={() => setAttemptId(item.attempt_id)}
                className={cn(
                  'rounded border border-border px-2 py-1 text-[11px] hover:bg-muted',
                  item.attempt_id === attemptId && 'bg-accent',
                )}
              >
                {item.attempt_id.slice(0, 8)} · {attemptLabel(item.status)}
              </button>
            ))}
          </div>
          {selected ? (
            <>
              <ReviewRow
                label="marker"
                status={selected.status}
                decision={markerDecision}
                reason={markerDecision === 'invalidated' ? selected.review?.invalidated_reason ?? null : null}
              />
              {selected.invalidated_reason ? (
                <p className="text-xs text-[color:var(--review)]">尝试已失效：{selected.invalidated_reason}</p>
              ) : null}
              {selected.status === 'completed' && !selected.invalidated_reason ? (
                <MarkerTable
                  key={`${selected.attempt_id}:${clusterId}`}
                  source={source}
                  attemptId={selected.attempt_id}
                  clusterId={clusterId}
                />
              ) : selected.invalidated_reason ? (
                <p className="text-xs text-muted-foreground">
                  该 marker 尝试已失效，不读取候选；系统不会自动修复或重跑。
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">
                  该 marker 尝试{attemptLabel(selected.status)}，不读取候选；系统不会自动重跑。
                </p>
              )}
            </>
          ) : null}
        </>
      )}
    </div>
  )
}

/** 项目运行详情的只读聚类探索：UMAP 选簇 + 该簇 marker 候选与复核事实。 */
export function ClusterExplorer({
  projectId,
  sessionId,
  runId,
  attempts,
}: {
  projectId: string
  sessionId: string
  runId: string
  attempts: RunAttempt[]
}) {
  const completed = attempts.filter((item) => item.status === 'completed' && item.attempt_id)
  const [picked, setPicked] = useState<{ attemptId: string | null; cluster: string | null }>({
    attemptId: null,
    cluster: null,
  })
  const [failure, setFailure] = useState<{ attemptId: string | null; failed: boolean }>({
    attemptId: null,
    failed: false,
  })
  const attemptId = completed.some((item) => item.attempt_id === picked.attemptId)
    ? picked.attemptId
    : (completed.at(-1)?.attempt_id ?? null)
  const selected = picked.attemptId === attemptId ? picked.cluster : null
  const plotFailed = failure.attemptId === attemptId && failure.failed
  const umap = useUmap(projectId, sessionId, runId, attemptId)
  const attempt = completed.find((item) => item.attempt_id === attemptId) ?? null
  const select = (cluster: string | null) => setPicked({ attemptId, cluster })
  const running = stageActivity({ attempts, executing: false }).running

  if (completed.length === 0) {
    const statuses = attempts.length
      ? attempts.map((item) => `${item.attempt_id?.slice(0, 8) ?? '未记录'} ${attemptLabel(item.status)}`).join('、')
      : '尚无聚类尝试'
    return (
      <p className="text-xs text-muted-foreground">
        没有已完成的聚类尝试，无法显示交互式 UMAP（{statuses}）；不会自动重跑。
      </p>
    )
  }

  const data = umap.phase === 'ready' ? umap.data : null
  const size = data?.cluster_sizes?.find((row) => row.cluster_id === selected) ?? null
  const source: MarkerSource | null =
    data?.filter_attempt_id && data.pca_attempt_id
      ? {
          sessionId,
          runId,
          filterAttemptId: data.filter_attempt_id,
          pcaAttemptId: data.pca_attempt_id,
          clusterAttemptId: data.attempt_id,
        }
      : null

  return (
    <div className="space-y-2 border-t border-border pt-2">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-medium">交互式 UMAP</span>
        <label className="flex items-center gap-1 text-muted-foreground">
          聚类尝试
          <select
            value={attemptId ?? ''}
            onChange={(event) => {
              setPicked({ attemptId: event.target.value, cluster: null })
              setFailure({ attemptId: event.target.value, failed: false })
            }}
            className="h-7 rounded border border-border bg-background px-1 text-xs text-foreground"
          >
            {completed.map((item) => (
              <option key={item.attempt_id} value={item.attempt_id}>
                {item.attempt_id!.slice(0, 8)} · {item.created_at?.slice(0, 19) ?? ''}
              </option>
            ))}
          </select>
        </label>
        {selected ? (
          <button type="button" className="rounded border border-border px-2 py-0.5 hover:bg-muted" onClick={() => select(null)}>
            清除选择
          </button>
        ) : null}
      </div>
      {attempts.some((item) => item.status !== 'completed') ? (
        <p className="text-xs text-muted-foreground">
          其他尝试不可交互：
          {attempts
            .filter((item) => item.status !== 'completed')
            .map((item) => `${item.attempt_id?.slice(0, 8) ?? '未记录'} ${attemptLabel(item.status)}`)
            .join('、')}
          ；不会自动重跑。
        </p>
      ) : null}

      {umap.phase === 'loading' ? <p className="text-xs text-muted-foreground">读取坐标…</p> : null}
      {umap.phase === 'error' ? (
        <div className="space-y-2">
          <p role="alert" className="text-xs text-[color:var(--review)]">
            交互式 UMAP 不可用：{umap.message}；不能用于复核。
          </p>
          {attempt?.attempt_id ? (
            <StaticFallback projectId={projectId} sessionId={sessionId} runId={runId} attemptId={attempt.attempt_id} />
          ) : null}
        </div>
      ) : null}
      {data ? (
        <>
          {data.blocked.length > 0 ? (
            <p className="text-xs text-[color:var(--review)]">{data.blocked.join('；')}</p>
          ) : null}
          {data.points?.length ? (
            <>
              {plotFailed ? (
                <div className="space-y-2">
                  <p role="alert" className="text-xs text-[color:var(--review)]">图表渲染失败；不能用于复核。</p>
                  <StaticFallback projectId={projectId} sessionId={sessionId} runId={runId} attemptId={data.attempt_id} />
                </div>
              ) : (
                <UmapPlot
                  data={data}
                  selected={selected}
                  onSelect={select}
                  onError={() => setFailure({ attemptId, failed: true })}
                />
              )}
              <div role="group" aria-label="簇列表" className="flex flex-wrap gap-1">
                {(data.cluster_sizes ?? []).map((row) => (
                  <button
                    key={row.cluster_id}
                    type="button"
                    aria-label={`簇 ${row.cluster_id}，${row.cells} 细胞`}
                    aria-pressed={selected === row.cluster_id}
                    onClick={() => select(selected === row.cluster_id ? null : row.cluster_id)}
                    className={cn(
                      'rounded border border-border px-2 py-1 text-[11px] hover:bg-muted',
                      selected === row.cluster_id && 'bg-accent',
                    )}
                  >
                    簇 {row.cluster_id} · {row.cells} 细胞
                  </button>
                ))}
              </div>
              <p role="status" aria-label="选择摘要" className="text-xs">
                {selected
                  ? `已选簇 ${selected} · ${size?.cells ?? '未记录'} 细胞 · 占比 ${size ? percent(size.proportion) : '未记录'}`
                  : `全图 · ${data.cells ?? '未记录'} 细胞 · ${data.clusters ?? '未记录'} 簇`}
              </p>
              {selected && source && attempt ? (
                <MarkerPanel
                  source={source}
                  clusterId={selected}
                  clusterAttempt={attempt}
                  running={running}
                />
              ) : null}
            </>
          ) : (
            <p className="text-xs text-muted-foreground">该尝试没有可绘制的坐标。</p>
          )}
        </>
      ) : null}
    </div>
  )
}
