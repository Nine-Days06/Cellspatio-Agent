import { useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchClusterCandidates,
  fetchClusterAnnotations,
  fetchKnowledgeSettings,
  fetchMarkers,
  fetchProjectRunArtifact,
  fetchProjectRunUmap,
  previewSelectedCluster,
  recordClusterAnnotation,
} from '@/lib/api'
import { MarkerTable } from '@/components/MarkerReview'
import type { MarkerSource } from '@/components/MarkerReview'
import { SelectedClusterPreview } from '@/components/SelectedClusterPreview'
import { navigate } from '@/lib/navigation'
import { stageClusterPreview } from '@/lib/selectedClusterHandoff'
import type {
  ClusterAnnotation,
  ClusterCandidates,
  ClusterFocus,
  ClusterPreview,
  MarkerState,
  ProjectRunUmap,
  RunAttempt,
} from '@/lib/types'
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

interface PlotlyApi {
  newPlot: (
    root: HTMLElement,
    data: unknown[],
    layout?: Record<string, unknown>,
    config?: Record<string, unknown>,
  ) => Promise<HTMLElement & {
    on: (event: string, handler: (event: { points?: { customdata?: unknown }[] }) => void) => void
  }>
  react: (root: HTMLElement, data: unknown[], layout?: Record<string, unknown>) => Promise<unknown>
  purge: (root: HTMLElement) => void
}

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
  const plot = useRef<{ on: (event: string, handler: (event: { points?: { customdata?: unknown }[] }) => void) => void } | null>(null)
  const plotly = useRef<PlotlyApi | null>(null)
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
    const current = host.current
    if (!current) return
    const container: HTMLDivElement = current
    let cancelled = false
    async function draw() {
      const Plotly = (await import('plotly.js-dist-min')).default as unknown as PlotlyApi
      if (cancelled) return
      const element = await Plotly.newPlot(
        container,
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
        Plotly.purge(element)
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
      plotly.current?.purge(container)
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

const APPLICABLE_LABEL: Record<string, string> = {
  yes: '组织匹配',
  no: '组织不匹配',
  unknown: '组织未知',
}

const RELATION_LABEL: Record<string, string> = {
  support: '支持依据',
  conflict: '冲突依据',
  unknown: '依据不明',
}

type CandidateState =
  | { phase: 'loading' }
  | { phase: 'error'; message: string }
  | { phase: 'ready'; data: ClusterCandidates }

/** 候选随簇与尝试身份读取；切换时丢弃旧响应。 */
function useCandidates(
  projectId: string,
  source: MarkerSource,
  markerAttemptId: string,
  clusterId: string,
): CandidateState {
  const identity = `${source.clusterAttemptId}:${markerAttemptId}:${clusterId}`
  const [state, setState] = useState<{ identity: string; value: CandidateState }>({
    identity: '',
    value: { phase: 'loading' },
  })
  useEffect(() => {
    let ignore = false
    setState({ identity, value: { phase: 'loading' } })
    fetchClusterCandidates(
      projectId,
      source.sessionId,
      source.runId,
      source.clusterAttemptId,
      markerAttemptId,
      clusterId,
    )
      .then((next) => {
        if (!ignore) setState({ identity, value: { phase: 'ready', data: next } })
      })
      .catch((err: Error) => {
        if (!ignore) setState({ identity, value: { phase: 'error', message: err.message } })
      })
    return () => {
      ignore = true
    }
  }, [identity, projectId, source.sessionId, source.runId, source.clusterAttemptId, markerAttemptId, clusterId])
  return state.identity === identity ? state.value : { phase: 'loading' }
}

/** 单簇候选只读展示；没有候选时明确写未知，不替代人工结论。 */
function CandidatePanel({ data }: { data: ClusterCandidates }) {
  return (
    <div className="space-y-1 rounded border border-border p-2">
      <p className="text-xs font-medium">候选细胞类型（探索性）</p>
      <p className="text-[11px] text-muted-foreground">
        只由本地结构化标志物条目按重合生成；不是细胞类型结论，需人工判断。
      </p>
      {data.blocked.map((reason) => (
        <p key={reason} className="text-xs text-[color:var(--review)]">
          {reason}
        </p>
      ))}
      {data.candidates.map((candidate) => (
        <div key={candidate.cell_type} className="space-y-0.5 border-t border-border/60 pt-1 text-xs">
          <p className="font-medium">
            {candidate.cell_type}
            <span className="ml-2 text-[11px] text-muted-foreground">
              {APPLICABLE_LABEL[candidate.applicable] ?? candidate.applicable}
            </span>
          </p>
          <p className="text-muted-foreground">匹配 marker：{candidate.matched_markers.join('、')}</p>
          {candidate.tissues.length > 0 ? (
            <p className="text-muted-foreground">条目组织：{candidate.tissues.slice(0, 5).join('、')}</p>
          ) : null}
          {candidate.evidence.length > 0 ? (
            <ul className="space-y-0.5">
              {candidate.evidence.map((item, index) => (
                <li key={item.evidence_key || index} className="text-[11px] text-muted-foreground">
                  {item.evidence_id ?? 'E?'} · {RELATION_LABEL[item.relation] ?? item.relation} ·{' '}
                  {item.url ? (
                    <a className="underline" href={item.url} target="_blank" rel="noreferrer">
                      {item.title || item.url}
                    </a>
                  ) : (
                    item.title || '未记录标题'
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[11px] text-muted-foreground">没有可定位的文献依据；依据未知。</p>
          )}
        </div>
      ))}
      {data.unknown || data.candidates.length === 0 ? (
        <p className="text-xs text-muted-foreground">没有由本地标志物条目支持的候选；结果未知。</p>
      ) : null}
      {data.notes.map((note) => (
        <p key={note} className="text-[11px] text-muted-foreground">
          {note}
        </p>
      ))}
    </div>
  )
}

const ANNOTATION_KIND_LABEL: Record<string, string> = {
  label: '暂定选择',
  unknown: '未知',
}

/** 记录暂定选择或未知；保存前不改变任何既有事实。 */
function AnnotationPanel({
  projectId,
  source,
  markerAttemptId,
  markerReviewId,
  clusterId,
  candidates,
}: {
  projectId: string
  source: MarkerSource
  markerAttemptId: string
  markerReviewId: string
  clusterId: string
  candidates: ClusterCandidates
}) {
  const identity = `${source.clusterAttemptId}:${markerAttemptId}:${clusterId}:${candidates.evidence_version}`
  const [history, setHistory] = useState<{ identity: string; items: ClusterAnnotation[] } | null>(
    null,
  )
  const [kind, setKind] = useState<'label' | 'unknown'>('label')
  const [label, setLabel] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    let ignore = false
    setHistory(null)
    fetchClusterAnnotations(projectId, source.sessionId, source.runId, source.clusterAttemptId, clusterId)
      .then((next) => {
        if (!ignore) setHistory({ identity, items: next.annotations })
      })
      .catch((err: Error) => {
        if (!ignore) setError(err.message)
      })
    return () => {
      ignore = true
    }
  }, [identity, projectId, source.sessionId, source.runId, source.clusterAttemptId, clusterId])

  const submit = () => {
    setError('')
    setSaved('')
    setSaving(true)
    recordClusterAnnotation(projectId, source.sessionId, source.runId, source.clusterAttemptId, {
      cluster_attempt_id: source.clusterAttemptId,
      marker_attempt_id: markerAttemptId,
      marker_review_id: markerReviewId,
      cluster_id: clusterId,
      kind,
      label: kind === 'unknown' ? '' : label,
      reason,
      evidence_version: candidates.evidence_version,
      revision: candidates.revision,
    })
      .then((next) => {
        setSaved(next.annotation.annotation_id)
        setReason('')
        setLabel('')
        return fetchClusterAnnotations(
          projectId,
          source.sessionId,
          source.runId,
          source.clusterAttemptId,
          clusterId,
        )
      })
      .then((next) => setHistory({ identity, items: next.annotations }))
      .catch((err: Error) => setError(err.message))
      .finally(() => setSaving(false))
  }

  return (
    <div className="space-y-1 rounded border border-border p-2">
      <p className="text-xs font-medium">记录判断</p>
      <p className="text-[11px] text-muted-foreground">
        记录绑定当前聚类尝试、marker 尝试、复核与候选证据版本；来源变化后只能作为历史查看。
      </p>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select
          aria-label="记录类型"
          value={kind}
          onChange={(event) => setKind(event.target.value as 'label' | 'unknown')}
          className="h-7 rounded border border-border bg-background px-1 text-xs"
        >
          <option value="label">暂定选择</option>
          <option value="unknown">未知</option>
        </select>
        {kind === 'label' ? (
          <input
            aria-label="暂定标签"
            value={label}
            onChange={(event) => setLabel(event.target.value)}
            placeholder="暂定细胞类型"
            maxLength={200}
            className="h-7 w-40 rounded border border-border bg-background px-2 text-xs"
          />
        ) : null}
        <input
          aria-label="判断理由"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="必填理由"
          maxLength={2000}
          className="h-7 flex-1 rounded border border-border bg-background px-2 text-xs"
        />
        <button
          type="button"
          disabled={saving || !reason.trim() || (kind === 'label' && !label.trim())}
          onClick={submit}
          className="rounded border border-border px-2 py-1 text-[11px] hover:bg-muted disabled:opacity-50"
        >
          {saving ? '保存中…' : '保存记录'}
        </button>
      </div>
      {error ? (
        <p role="alert" className="text-xs text-[color:var(--review)]">
          {error}
        </p>
      ) : null}
      {saved ? <p className="text-xs text-muted-foreground">记录已保存。</p> : null}
      {history?.identity === identity && history.items.length > 0 ? (
        <ul className="space-y-1">
          {history.items.map((item) => (
            <li key={item.annotation_id} className="text-[11px] text-muted-foreground">
              {item.current ? '当前' : '历史'} · {ANNOTATION_KIND_LABEL[item.kind]}：
              {item.label} · {item.reason}
              {item.invalidated_reason ? `（${item.invalidated_reason}）` : ''}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

/** 只有当前接受复核才挂载；候选与记录共用同一份身份。 */
function AcceptedCandidate({
  projectId,
  source,
  markerAttemptId,
  clusterId,
}: {
  projectId: string
  source: MarkerSource
  markerAttemptId: string
  clusterId: string
}) {
  const state = useCandidates(projectId, source, markerAttemptId, clusterId)
  if (state.phase === 'loading') return <p className="text-xs text-muted-foreground">读取候选…</p>
  if (state.phase === 'error') {
    return (
      <p role="alert" className="text-xs text-[color:var(--review)]">
        {state.message}
      </p>
    )
  }
  return (
    <>
      <CandidatePanel data={state.data} />
      {state.data.review &&
      state.data.blocked.length === 0 &&
      state.data.evidence_version !== '' ? (
        <AnnotationPanel
          projectId={projectId}
          source={source}
          markerAttemptId={markerAttemptId}
          markerReviewId={state.data.review.review_id}
          clusterId={clusterId}
          candidates={state.data}
        />
      ) : null}
    </>
  )
}

function MarkerPanel({
  source,
  projectId,
  clusterId,
  clusterAttempt,
  running,
  focusedMarkerAttemptId = null,
  onClearFocus,
  onReference,
}: {
  source: MarkerSource
  projectId: string
  clusterId: string
  clusterAttempt: RunAttempt
  running: boolean
  focusedMarkerAttemptId?: string | null
  onClearFocus?: () => void
  onReference: (preview: ClusterPreview, retrievalBackend: string | null) => void
}) {
  const [state, setState] = useState<MarkerState | null>(null)
  const [error, setError] = useState('')
  const [attemptId, setAttemptId] = useState<string | null>(null)
  const [focusMissing, setFocusMissing] = useState(false)
  const [preview, setPreview] = useState<ClusterPreview | null>(null)
  const [retrievalBackend, setRetrievalBackend] = useState<string | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const previewRequest = useRef(0)
  useEffect(() => {
    let ignore = false
    previewRequest.current += 1
    setState(null)
    setError('')
    setAttemptId(null)
    setFocusMissing(false)
    setPreview(null)
    setPreviewError('')
    fetchMarkers(source)
      .then((next) => {
        if (ignore) return
        setState(next)
        const focused = focusedMarkerAttemptId
          ? next.attempts.find((item) => item.attempt_id === focusedMarkerAttemptId)
          : undefined
        setFocusMissing(Boolean(focusedMarkerAttemptId) && !focused)
        setAttemptId(
          focused
            ? focused.attempt_id
            : focusedMarkerAttemptId
              ? null
              : (next.attempts.at(-1)?.attempt_id ?? null),
        )
      })
      .catch((err: Error) => {
        if (!ignore) setError(err.message)
      })
    return () => {
      ignore = true
      previewRequest.current += 1
    }
  }, [
    source.sessionId,
    source.runId,
    source.filterAttemptId,
    source.pcaAttemptId,
    source.clusterAttemptId,
    focusedMarkerAttemptId,
  ])

  async function handlePreview(markerAttemptId: string): Promise<void> {
    const request = ++previewRequest.current
    setPreviewing(true)
    setPreviewError('')
    setPreview(null)
    try {
      const [value, settings] = await Promise.all([
        previewSelectedCluster(
          projectId,
          source.sessionId,
          source.runId,
          source.clusterAttemptId,
          markerAttemptId,
          clusterId,
        ),
        fetchKnowledgeSettings().catch(() => null),
      ])
      if (request !== previewRequest.current) return
      setPreview(value)
      setRetrievalBackend(settings?.backend ?? null)
    } catch (err) {
      if (request !== previewRequest.current) return
      setPreviewError(err instanceof Error ? err.message : '预览失败')
    } finally {
      if (request === previewRequest.current) setPreviewing(false)
    }
  }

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
                onClick={() => {
                  previewRequest.current += 1
                  setAttemptId(item.attempt_id)
                  setPreview(null)
                  setPreviewing(false)
                  setPreviewError('')
                  onClearFocus?.()
                }}
                className={cn(
                  'rounded border border-border px-2 py-1 text-[11px] hover:bg-muted',
                  item.attempt_id === attemptId && 'bg-accent',
                )}
              >
                {item.attempt_id.slice(0, 8)} · {attemptLabel(item.status)}
              </button>
            ))}
          </div>
          {focusMissing ? (
            <p role="alert" className="text-xs text-[color:var(--review)]">
              原引用的 marker 尝试已缺失，无法核对；未自动改用其他尝试。
            </p>
          ) : null}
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
                <>
                  <MarkerTable
                    key={`${selected.attempt_id}:${clusterId}`}
                    source={source}
                    attemptId={selected.attempt_id}
                    clusterId={clusterId}
                  />
                  {markerDecision === 'accepted' ? (
                    <>
                      <AcceptedCandidate
                        key={`${selected.attempt_id}:${clusterId}`}
                        projectId={projectId}
                        source={source}
                        markerAttemptId={selected.attempt_id}
                        clusterId={clusterId}
                      />
                      <button
                        type="button"
                        disabled={previewing}
                        onClick={() => void handlePreview(selected.attempt_id)}
                        className="min-h-11 rounded-lg border border-border px-3 py-2 text-xs hover:bg-muted disabled:opacity-50"
                      >
                        {previewing ? '生成预览…' : '预览并引用到方法讨论'}
                      </button>
                      {previewError ? (
                        <p role="alert" className="text-xs text-destructive">
                          {previewError}
                        </p>
                      ) : null}
                      {preview ? (
                        <SelectedClusterPreview
                          preview={preview}
                          retrievalBackend={retrievalBackend}
                          onConfirm={() => {
                            onReference(preview, retrievalBackend)
                            setPreview(null)
                          }}
                          onCancel={() => setPreview(null)}
                        />
                      ) : null}
                    </>
                  ) : null}
                </>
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
  focus = null,
  onClearFocus,
}: {
  projectId: string
  sessionId: string
  runId: string
  attempts: RunAttempt[]
  focus?: ClusterFocus | null
  onClearFocus?: () => void
}) {
  const completed = attempts.filter((item) => item.status === 'completed' && item.attempt_id)
  const [picked, setPicked] = useState<{ attemptId: string | null; cluster: string | null }>({
    attemptId: focus?.cluster_attempt_id ?? null,
    cluster: focus?.cluster_id ?? null,
  })
  const [failure, setFailure] = useState<{ attemptId: string | null; failed: boolean }>({
    attemptId: null,
    failed: false,
  })
  useEffect(() => {
    if (!focus) return
    setPicked({ attemptId: focus.cluster_attempt_id, cluster: focus.cluster_id })
    setFailure({ attemptId: null, failed: false })
  }, [focus?.cluster_attempt_id, focus?.cluster_id])
  const focusAttempt = focus
    ? completed.find((item) => item.attempt_id === focus.cluster_attempt_id)
    : null
  const focusMissing = Boolean(focus) && !focusAttempt
  const attemptId = focusMissing
    ? null
    : completed.some((item) => item.attempt_id === picked.attemptId)
      ? picked.attemptId
      : (completed.at(-1)?.attempt_id ?? null)
  const selected = picked.attemptId === attemptId ? picked.cluster : null
  const plotFailed = failure.attemptId === attemptId && failure.failed
  const umap = useUmap(projectId, sessionId, runId, attemptId)
  const attempt = completed.find((item) => item.attempt_id === attemptId) ?? null
  const select = (cluster: string | null) => setPicked({ attemptId, cluster })
  const running = stageActivity({ attempts, executing: false }).running

  if (focusMissing) {
    return (
      <div className="space-y-2 border-t border-border pt-2">
        <p role="alert" className="text-xs text-[color:var(--review)]">
          原引用的聚类尝试 {focus?.cluster_attempt_id.slice(0, 8)} 已缺失或不可用；没有自动改用其他尝试。
        </p>
        {onClearFocus ? (
          <button
            type="button"
            onClick={onClearFocus}
            className="min-h-11 rounded-lg border border-border px-3 py-2 text-xs hover:bg-muted"
          >
            查看本运行其他尝试
          </button>
        ) : null}
      </div>
    )
  }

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
  const usableSizes = (data?.cluster_sizes ?? []).filter((row) =>
    Number.isFinite(Number(row.cells)),
  )
  const size = usableSizes.find((row) => String(row.cluster_id) === String(selected)) ?? null
  const focusSize =
    usableSizes.find((row) => String(row.cluster_id) === String(focus?.cluster_id)) ?? null
  const focusClusterMissing =
    Boolean(focus && data && focus.cluster_attempt_id === attemptId) &&
    (!focusSize || Number(focusSize.cells) <= 0)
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
              onClearFocus?.()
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
          <button
            type="button"
            className="rounded border border-border px-2 py-0.5 hover:bg-muted"
            onClick={() => {
              select(null)
              onClearFocus?.()
            }}
          >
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
                  selected={focusClusterMissing ? null : selected}
                  onSelect={select}
                  onError={() => setFailure({ attemptId, failed: true })}
                />
              )}
              <div role="group" aria-label="簇列表" className="flex flex-wrap gap-1">
                {usableSizes.map((row) => (
                  <button
                    key={row.cluster_id}
                    type="button"
                    aria-label={`簇 ${row.cluster_id}，${row.cells} 细胞`}
                    aria-pressed={selected === row.cluster_id}
                    onClick={() => {
                      select(selected === row.cluster_id ? null : row.cluster_id)
                      onClearFocus?.()
                    }}
                    className={cn(
                      'rounded border border-border px-2 py-1 text-[11px] hover:bg-muted',
                      selected === row.cluster_id && 'bg-accent',
                    )}
                  >
                    簇 {row.cluster_id} · {row.cells} 细胞
                  </button>
                ))}
              </div>
              {focusClusterMissing ? (
                <div className="space-y-2">
                  <p role="alert" className="text-xs text-[color:var(--review)]">
                    原引用的簇 {focus?.cluster_id} 已缺失或无法核对；保留原尝试与簇身份，未自动改用其他簇。
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      select(null)
                      onClearFocus?.()
                    }}
                    className="min-h-11 rounded-lg border border-border px-3 py-2 text-xs hover:bg-muted"
                  >
                    清除原引用定位
                  </button>
                </div>
              ) : (
                <p role="status" aria-label="选择摘要" className="text-xs">
                  {selected
                    ? `已选簇 ${selected} · ${size?.cells ?? '未记录'} 细胞 · 占比 ${size ? percent(size.proportion) : '未记录'}`
                    : `全图 · ${data.cells ?? '未记录'} 细胞 · ${data.clusters ?? '未记录'} 簇`}
                </p>
              )}
              {selected && source && attempt && !focusClusterMissing ? (
                <MarkerPanel
                  key={`${attempt.attempt_id}:${selected}`}
                  source={source}
                  projectId={projectId}
                  clusterId={selected}
                  clusterAttempt={attempt}
                  running={running}
                  focusedMarkerAttemptId={
                    focus && focus.cluster_attempt_id === attempt.attempt_id
                      ? focus.marker_attempt_id
                      : null
                  }
                  onClearFocus={onClearFocus}
                  onReference={(preview, retrievalBackend) => {
                    stageClusterPreview(preview.identity.session_id, preview, retrievalBackend)
                    navigate('/workspace', `session=${encodeURIComponent(preview.identity.session_id)}`)
                  }}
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
