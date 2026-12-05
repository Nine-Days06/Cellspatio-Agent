import { useEffect, useMemo, useRef, useState } from 'react'
import type { ColumnDef } from '@tanstack/react-table'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { DataTable } from '@/components/DataTable'
import { StageSection } from '@/components/StageSection'
import { executeMarkers, fetchMarkerCandidates, fetchMarkers, markerDiagnosticPath, recordClusterAcceptance, recordClusterRejection, reviewMarkers } from '@/lib/api'
import { stageActivity } from '@/lib/stageActivity'
import { evaluateStageGate, isAttemptedByBinding } from '@/lib/stageGate'
import { useStageReview } from '@/lib/useStageReview'
import type { MarkerCandidate, MarkerState } from '@/lib/types'
import { AnalysisImage } from '@/components/AnalysisImage'

export type MarkerSource = { sessionId: string; runId: string; filterAttemptId: string; pcaAttemptId: string; clusterAttemptId: string }

/** 只读分页与绘图始终绑定确切 attempt；切换身份丢弃旧响应。 */
export function MarkerTable({ source, attemptId, clusterId = null }: { source: MarkerSource; attemptId: string; clusterId?: string | null }) {
  const [rows, setRows] = useState<MarkerCandidate[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [detail, setDetail] = useState<MarkerCandidate | null>(null)
  const [error, setError] = useState('')
  const detailRef = useRef<HTMLElement>(null)
  const restoreFocusRef = useRef<HTMLElement | null>(null)
  const { sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId } = source
  useEffect(() => {
    if (!detail) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setDetail(null)
    }
    window.addEventListener('keydown', onKey)
    detailRef.current?.querySelector<HTMLElement>('button')?.focus()
    return () => {
      window.removeEventListener('keydown', onKey)
      restoreFocusRef.current?.focus()
    }
  }, [detail])
  useEffect(() => {
    let ignore = false
    setRows([]); setTotal(null); setDetail(null); setError(''); setLoading(true)
    async function loadAll() {
      let offset = 0
      let all: MarkerCandidate[] = []
      while (!ignore) {
        const page = await fetchMarkerCandidates(
          { sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId },
          attemptId,
          offset,
          clusterId,
        )
        if (ignore) return
        all = all.concat(page.rows)
        setRows(all)
        setTotal(page.total)
        if (page.rows.length === 0 || all.length >= page.total) break
        offset = page.offset + page.rows.length
      }
      if (!ignore) setLoading(false)
    }
    void loadAll().catch((err: Error) => {
      if (!ignore) {
        setError(err.message)
        setLoading(false)
      }
    })
    return () => { ignore = true }
  }, [sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId, attemptId, clusterId])
  const columns = useMemo<ColumnDef<MarkerCandidate, unknown>[]>(() => [
    { accessorKey: 'cluster_id', header: '簇', size: 70 },
    { accessorKey: 'feature_id', header: '原 feature ID', size: 150 },
    { accessorKey: 'symbol', header: 'symbol', size: 110 },
    { accessorKey: 'feature_key', header: '分析键', size: 160 },
    {
      accessorKey: 'avg_log2FC',
      header: 'avg_log2FC',
      size: 110,
      cell: ({ getValue }) => Number(getValue()).toPrecision(4),
    },
    {
      id: 'pct.1',
      accessorFn: (row) => row['pct.1'],
      header: 'pct.1',
      size: 70,
      cell: ({ getValue }) => Number(getValue()).toPrecision(4),
    },
    {
      id: 'pct.2',
      accessorFn: (row) => row['pct.2'],
      header: 'pct.2',
      size: 70,
      cell: ({ getValue }) => Number(getValue()).toPrecision(4),
    },
    {
      accessorKey: 'p_val',
      header: 'raw p',
      size: 110,
      cell: ({ getValue }) => Number(getValue()).toPrecision(4),
    },
    {
      accessorKey: 'p_val_adj',
      header: 'Bonferroni p',
      size: 130,
      cell: ({ getValue }) => Number(getValue()).toPrecision(4),
    },
  ], [])
  return <div className="space-y-2">
    {error && <p role="alert">{error}</p>}
    <p role="status">
      候选 {(total ?? rows.length).toLocaleString()} 条
      {total !== null && ` · 已加载 ${rows.length.toLocaleString()}`}
    </p>
    <DataTable
      rows={rows}
      columns={columns}
      getRowId={(row) => `${row.cluster_id}:${row.feature_key}`}
      loading={loading}
      filterPlaceholder="筛选簇、symbol 或统计值…"
      emptyText={
        loading
          ? '读取候选表…'
          : clusterId
            ? `簇 ${clusterId} 没有候选；其他簇可能有结果。`
            : '没有候选'
      }
      onOpenRow={(row) => {
        restoreFocusRef.current = document.activeElement as HTMLElement | null
        setDetail(row)
      }}
    />
    <p className="text-xs text-muted-foreground">表头固定，列宽可拖动；上下键移动行，Enter 或双击查看完整元数据。</p>
    {detail && (
      <>
        <div
          aria-hidden="true"
          className="fixed inset-0 z-40 bg-black/20"
          onClick={() => setDetail(null)}
        />
        <aside
          ref={detailRef}
          aria-label="marker 行详情"
          className="fixed inset-y-0 right-0 z-50 flex w-[min(360px,92vw)] flex-col border-l border-border bg-card text-xs shadow-xl"
        >
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2">
            <span className="font-medium">簇 {detail.cluster_id} · {detail.symbol}</span>
            <button
              type="button"
              className="rounded px-2 py-0.5 hover:bg-muted"
              onClick={() => setDetail(null)}
            >
              关闭
            </button>
          </div>
          <dl className="grid min-h-0 flex-1 grid-cols-[auto_1fr] content-start gap-x-3 gap-y-1 overflow-auto p-3">
            {Object.entries(detail).map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="font-mono text-muted-foreground">{key}</dt>
                <dd className="break-all">{String(value)}</dd>
              </div>
            ))}
          </dl>
        </aside>
      </>
    )}
  </div>
}

/** 人工接受与 marker 是两次独立明确动作；恢复、刷新与失败只 GET。 */
export function MarkerReview({ sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId, revision, disabled = false, onRunning, onRecorded }: MarkerSource & {
  revision: number; disabled?: boolean; onRunning?: (active: boolean) => void; onRecorded?: () => void
}) {
  const source = { sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId }
  const [accepted, setAccepted] = useState(false)
  const [reviewReason, setReviewReason] = useState('')
  const [reason, setReason] = useState('')
  const [markerReasons, setMarkerReasons] = useState<Record<string, string>>({})
  const stage = useStageReview<MarkerState>({
    load: () => fetchMarkers(source),
    deps: [sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId, revision],
    isRunning: (snapshot, executing) => stageActivity({ attempts: snapshot?.attempts, executing }).selfRunning,
    onRunning,
    onRecorded,
  })
  const state = stage.state
  const review = state?.cluster_review ?? null
  const { busy, executing, error } = stage
  const running = stageActivity({ attempts: state?.attempts, executing }).running

  useEffect(() => {
    setAccepted(false); setReviewReason(''); setReason(''); setMarkerReasons({})
    // 身份变化时丢弃未保存依据；hook 负责清空记录并重新读取。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, runId, filterAttemptId, pcaAttemptId, clusterAttemptId, revision])

  async function refresh() {
    setAccepted(false); setReviewReason(''); setReason(''); setMarkerReasons({})
    await stage.refresh({ clearError: true })
  }

  async function recoverSnapshot() {
    await stage.recover(() => fetchMarkers(source))
  }

  async function submit(kind: 'accept' | 'reject' | 'execute') {
    if (kind === 'accept') {
      if (!review?.binding_sha256 || !accepted || !reviewReason.trim()) return
    } else if (kind === 'reject') {
      if (!review?.binding_sha256 || !reviewReason.trim()) return
    } else if (!state?.binding_sha256 || !state.review || !reason.trim()) return
    const current = stage.state
    if (!current) return
    const reasonText = reviewReason.trim()
    const executeReason = reason.trim()
    const result = await stage.perform(async () => {
      try {
        if (kind === 'accept') {
          const nextReview = await recordClusterAcceptance(source, current.cluster_review.binding_sha256!, current.cluster_review.revision, reasonText)
          const next = await fetchMarkers(source)
          return { ...next, cluster_review: { ...next.cluster_review, ...nextReview } }
        }
        if (kind === 'reject') {
          const nextReview = await recordClusterRejection(source, current.cluster_review.binding_sha256!, current.cluster_review.revision, reasonText)
          const next = await fetchMarkers(source)
          return { ...next, cluster_review: { ...next.cluster_review, ...nextReview } }
        }
        return await executeMarkers(source, current.binding_sha256!, current.review!.review_id, current.revision, executeReason)
      } catch (err) {
        // 失败只读恢复；generation 已变化时 hook 不会落地旧结果。
        await recoverSnapshot()
        throw err
      }
    }, { executing: kind === 'execute', recorded: true })
    if (result !== 'ok') return
    if (kind === 'accept') { setAccepted(false); setReviewReason('') }
    else if (kind === 'reject') setReviewReason('')
    else setReason('')
  }

  async function submitMarkerReview(attemptId: string, decision: 'accepted' | 'rejected') {
    const reviewReasonText = markerReasons[attemptId]?.trim()
    if (!state || !reviewReasonText) return
    const current = stage.state
    if (!current) return
    const result = await stage.perform(async () => {
      try {
        return await reviewMarkers(source, attemptId, decision, current.revision, reviewReasonText)
      } catch (err) {
        await recoverSnapshot()
        throw err
      }
    }, { recorded: true })
    if (result === 'ok') setMarkerReasons((previous) => ({ ...previous, [attemptId]: '' }))
  }

  const reviewGateFacts = {
    disabled,
    blocked: review?.blocked ?? [],
    busy,
    running,
    reasonProvided: reviewReason.trim().length > 0,
  }
  const acceptGate = evaluateStageGate({
    ...reviewGateFacts,
    stage: 'marker',
    action: 'accept',
    bindingExists: !!review?.binding_sha256,
    hasClusterAcceptance: !!review?.current,
    accepted,
  })
  const rejectGate = evaluateStageGate({
    ...reviewGateFacts,
    stage: 'marker',
    action: 'reject',
    bindingExists: !!review?.binding_sha256,
  })
  const attempted = isAttemptedByBinding(state?.attempts ?? [], state?.binding_sha256)
  const executeGate = evaluateStageGate({
    stage: 'marker',
    action: 'execute',
    bindingExists: !!state?.binding_sha256,
    hasClusterAcceptance: !!state?.review,
    disabled,
    bindingAttempted: attempted,
    blocked: state?.blocked ?? [],
    busy,
    running,
    reasonProvided: reason.trim().length > 0,
  })
  return <StageSection label="聚类接受与 marker 独立授权" title="探索性聚类接受 → marker · 两次独立记录">
    <p>接受只记录本地事实，不执行 R，也不代表科学认可。marker 比较每簇与其余所有细胞；不含细胞类型注释。</p>
    {error && <p role="alert">{error}</p>}
    {review?.blocked.map((text) => <p role="alert" key={text}>{text}</p>)}
    <details open={!review?.current}><summary>探索性聚类接受记录</summary>
    <label className="flex items-start gap-2"><input type="checkbox" checked={accepted} disabled={!acceptGate.available} onChange={(event) => setAccepted(event.target.checked)} /><span>我接受当前探索性聚类继续寻找候选 marker（不是科学认可）</span></label>
    <label className="block space-y-1"><span>探索性聚类接受依据 / 拒绝原因（仅本地）</span><Textarea maxLength={2000} disabled={!rejectGate.available} value={reviewReason} onChange={(event) => setReviewReason(event.target.value)} /></label>
    <div className="flex flex-wrap gap-2">
      <span title={acceptGate.blockerText || undefined}><Button disabled={!acceptGate.allowed} onClick={() => void submit('accept')}>仅保存探索性聚类接受</Button></span>
      <span title={rejectGate.blockerText || undefined}><Button variant="outline" disabled={!rejectGate.allowed} onClick={() => void submit('reject')}>拒绝此聚类</Button></span>
    </div>
    {review?.latest_decision?.decision === 'rejected' && <p role="status">最新记录：已拒绝 · {review.latest_decision.reason}{review.latest_decision.invalidated_reason ? ` · ${review.latest_decision.invalidated_reason}` : ''}</p>}
    {!!review?.history.length && <details><summary>本地聚类接受历史（不进入对话或知识库）</summary>{review.history.map((r) => <div className="break-words py-1" key={r.review_id}><p>{r.reason}</p><p className="text-xs">{r.created_at} · {r.invalidated_reason ?? '当前新授权依据'}</p></div>)}</details>}
    </details>
    {review?.current && <p role="status">已记录探索性接受；marker 仍需独立授权。</p>}
    {state?.blocked.map((text) => <p role="alert" key={text}>{text}</p>)}
    <details open={!attempted || running}><summary>marker 协议与独立授权</summary>
    <p>固定 Seurat + Presto 1.1.0 全细胞 Wilcoxon：min.pct 0.01、|log2FC| ≥ 0.1、raw p &lt; 0.01，双向候选；Bonferroni 按全部 RNA 基因校正。seed 42、单线程、最多 300 秒；不会抽样、调参或后备。</p>
    <p className="text-xs text-muted-foreground">至少两簇，每簇及其余各至少 3 细胞。重复使用聚类数据的 p 值仅供探索，不能替代生物学重复。正向每簇 top 5 用于点图；无候选不是检验失败。</p>
    {state && <details><summary>marker 固定协议与授权绑定</summary><pre className="whitespace-pre-wrap break-all text-xs">{JSON.stringify(state.protocol, null, 2)}</pre><code className="block break-all text-xs">{state.binding_sha256 ?? '不可新授权'}</code></details>}
    <label className="block space-y-1"><span>marker 授权依据（仅本地）</span><Textarea maxLength={2000} disabled={!executeGate.available} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    <span title={executeGate.blockerText || undefined}><Button disabled={!executeGate.allowed} onClick={() => void submit('execute')}>{running ? 'marker 运行中…' : '独立授权并执行 marker'}</Button></span>
    </details>
    <Button variant="outline" disabled={busy} onClick={() => void refresh()}>只读刷新 marker 与接受记录</Button>
    {running && <p role="status">marker 运行中；该 run 上游修改、再次接受与删除暂不可用。</p>}
    <p className="text-xs text-muted-foreground">停在 marker_review / unreviewed。失败、中断、刷新不自动重跑；新执行必须重新明确记录聚类接受并独立授权。不调用 LLM 或 KG，不改写父对象。</p>
    {state?.attempts.map((a) => {
      const reviewGate = evaluateStageGate({
        stage: 'marker',
        action: 'review',
        disabled,
        blocked: state.blocked,
        busy,
        running,
        reasonProvided: !!markerReasons[a.attempt_id]?.trim(),
      })
      return <div key={a.attempt_id} className="space-y-2">
        <p role="status">{({ running: 'marker 运行中', completed: 'marker 候选已保存，科学未复核', failed: 'marker 失败，需要人工处理', interrupted: 'marker 中断，需要人工处理' })[a.status]}</p>
        {a.error && <p role="alert">{a.error}</p>}{a.invalidated_reason && <p role="alert">{a.invalidated_reason}</p>}
        {a.result && !a.invalidated_reason && <>
          <p>{a.result.marker_rows.toLocaleString()} 条候选（正向 {a.result.positive_rows.toLocaleString()} / 负向 {a.result.negative_rows.toLocaleString()}） · {a.result.cells.toLocaleString()} 全细胞</p>
          <details><summary>查看每簇候选摘要</summary><ul className="space-y-2 text-sm">{a.result.cluster_summary.map((g) => <li key={g.cluster_id}>簇 {g.cluster_id} · {g.cells} vs 其余 {g.rest_cells} · 正 {g.positive_markers} / 负 {g.negative_markers} · {g.result_status === 'no_returned_candidates' ? '检验完成，无通过固定阈值候选' : '已返回候选'}</li>)}</ul></details>
          <details><summary>marker 执行身份与版本</summary><code className="block break-all text-xs">{a.attempt_id}</code><p className="break-all text-xs">{a.result.versions.join(' / ')}</p></details>
          <AnalysisImage src={markerDiagnosticPath(source, a.attempt_id)} alt="未复核正向 marker 候选点图：面积为表达比例，颜色为平均归一化表达的 log1p；不是细胞类型注释" />
          <MarkerTable key={`${sessionId}:${runId}:${clusterAttemptId}:${a.attempt_id}`} source={source} attemptId={a.attempt_id} />
          <div className="space-y-1 border-t border-border pt-2">
            <p className="text-xs">marker 结果复核（仅本地事实，不改变科学状态）</p>
            {a.review && <p className="text-xs">最新：{a.review.decision === 'accepted' ? '接受' : '拒绝'} · {a.review.reason}{a.review.invalidated_reason ? ` · ${a.review.invalidated_reason}` : ''}</p>}
            <label className="block space-y-1"><span>marker 复核理由（仅本地）</span><Textarea maxLength={2000} disabled={!reviewGate.available} value={markerReasons[a.attempt_id] ?? ''} onChange={(event) => setMarkerReasons((previous) => ({ ...previous, [a.attempt_id]: event.target.value }))} /></label>
            <div className="flex flex-wrap gap-2">
              <Button disabled={!reviewGate.allowed} onClick={() => void submitMarkerReview(a.attempt_id, 'accepted')}>记录 marker 接受</Button>
              <Button variant="outline" disabled={!reviewGate.allowed} onClick={() => void submitMarkerReview(a.attempt_id, 'rejected')}>记录 marker 拒绝</Button>
            </div>
          </div>
        </>}
      </div>
    })}
  </StageSection>
}
