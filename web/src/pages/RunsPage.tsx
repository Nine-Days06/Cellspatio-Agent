import { useMemo } from 'react'
import { AlertTriangle, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ClusterExplorer } from '@/components/ClusterExplorer'
import { RunComparison } from '@/components/RunComparison'
import { RunArtifactViewer, bytesText, timeText } from '@/components/RunArtifactViewer'
import { navigate, useSearch } from '@/lib/navigation'
import { useProjectRun, useProjectRuns, useProjects } from '@/lib/queries'
import { STAGE_STATUS_LABEL, executionStatusLabel } from '@/lib/stageLabels'
import { parseRunSide, runSideParam } from '@/lib/runComparison'
import { cn } from '@/lib/utils'
import type {
  ClusterFocus,
  ProjectRunDetail,
  ProjectRunStage,
  ProjectRunSummary,
  RunChecklistItem,
  RunAttempt,
  RunReviewRecord,
  StageStatus,
} from '@/lib/types'

const STATUS_CLASS: Record<StageStatus, string> = {
  unknown: 'bg-muted text-muted-foreground',
  pending: 'bg-muted text-muted-foreground',
  blocked: 'bg-muted text-muted-foreground',
  running: 'bg-[color:var(--review)]/15 text-[color:var(--review)]',
  review: 'bg-[color:var(--review)]/15 text-[color:var(--review)]',
  done: 'bg-primary/10 text-primary',
  failed: 'bg-destructive/10 text-destructive',
}

function jsonText(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? ''
}

function StatusBadge({ status }: { status: StageStatus }) {
  return (
    <span className={cn('rounded-full px-2 py-0.5 text-[11px]', STATUS_CLASS[status])}>
      {STAGE_STATUS_LABEL[status]}
    </span>
  )
}

function ExecutionBadge({ stage }: { stage: ProjectRunStage }) {
  const execution = stage.execution_status
  const tone: StageStatus =
    execution === 'interrupted' || execution === 'failed'
      ? 'failed'
      : execution === 'running'
        ? 'running'
        : execution === 'completed' || execution === 'succeeded'
          ? 'done'
          : stage.status
  return (
    <span className={cn('rounded-full px-2 py-0.5 text-[11px]', STATUS_CLASS[tone])}>
      {executionStatusLabel(execution, stage.status)}
    </span>
  )
}

const CHECKLIST_LABEL: Record<RunChecklistItem['status'], string> = {
  recorded: '已记录',
  missing: '缺失',
  check: '待核对',
  invalidated: '已失效',
}

const CHECKLIST_CLASS: Record<RunChecklistItem['status'], string> = {
  recorded: 'bg-primary/10 text-primary',
  missing: 'bg-muted text-muted-foreground',
  check: 'bg-[color:var(--review)]/15 text-[color:var(--review)]',
  invalidated: 'bg-destructive/10 text-destructive',
}

/** 只读证据清单：只陈述已记录事实，不给出科学结论。 */
function EvidenceChecklist({ items }: { items: RunChecklistItem[] }) {
  return (
    <section className="space-y-2 rounded-md border border-border p-3">
      <div className="space-y-1">
        <h3 className="text-sm font-medium">证据检查清单</h3>
        <p className="text-xs text-muted-foreground">
          清单通过只表示所列证据可核查；细胞类型判断仍由人工记录。
        </p>
      </div>
      <ul className="space-y-1.5">
        {items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-baseline gap-2 text-xs">
            <span className={cn('rounded-full px-2 py-0.5 text-[11px]', CHECKLIST_CLASS[item.status])}>
              {CHECKLIST_LABEL[item.status]}
            </span>
            <span className="font-medium">{item.label}</span>
            <span className="text-muted-foreground">{item.detail}</span>
            {item.sources.length > 0 ? (
              <span className="text-muted-foreground">
                来源：{item.sources.map((source) => `${source.stage}/${source.attempt_id}`).join('、')}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  )
}

function ReviewLine({ review }: { review: RunReviewRecord }) {
  const outcome = review.outcome ?? '已记录'
  return (
    <li className="rounded border border-border px-2 py-1.5 text-xs">
      <span className={review.current ? 'text-foreground' : 'text-muted-foreground'}>
        {review.current ? '当前' : '历史'} · {outcome}
      </span>
      {review.dims?.length ? <span className="ml-2">维度 {review.dims.join(', ')}</span> : null}
      <span className="ml-2 text-muted-foreground">{timeText(review.created_at)}</span>
      {review.reason ? <p className="mt-1 text-muted-foreground">理由：{review.reason}</p> : null}
      {!review.current && review.invalidated_reason ? (
        <p className="mt-1 text-[color:var(--review)]">失效：{review.invalidated_reason}</p>
      ) : null}
    </li>
  )
}

function AttemptCard({ attempt }: { attempt: RunAttempt }) {
  const review = attempt.review
  return (
    <li className="space-y-2 rounded-md border border-border p-2.5 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono">{attempt.attempt_id ?? '尝试'}</span>
        <span className="text-muted-foreground">{attempt.status}</span>
        <span className="ml-auto text-muted-foreground">
          {timeText(attempt.created_at)}
          {attempt.finished_at ? ` → ${timeText(attempt.finished_at)}` : ''}
        </span>
      </div>
      <p className="text-muted-foreground">
        工具版本：{attempt.tool_version || '缺失'}
        {attempt.missing.length > 0 ? ` · 缺失：${attempt.missing.join('、')}` : ''}
      </p>
      <details>
        <summary className="cursor-pointer text-muted-foreground">参数 / 协议</summary>
        <pre className="mt-1 max-h-56 overflow-auto rounded bg-muted/40 p-2 text-[11px]">
          {attempt.parameters ? jsonText(attempt.parameters) : '未记录'}
        </pre>
      </details>
      <details>
        <summary className="cursor-pointer text-muted-foreground">结果摘要</summary>
        <pre className="mt-1 max-h-56 overflow-auto rounded bg-muted/40 p-2 text-[11px]">
          {attempt.result ? jsonText(attempt.result) : attempt.error || '未记录'}
        </pre>
      </details>
      {review ? (
        <p className={review.current ? 'text-foreground' : 'text-muted-foreground'}>
          复核：{review.current ? '当前' : '历史'} · {review.status}
          {review.invalidated_reason ? `（${review.invalidated_reason}）` : ''}
        </p>
      ) : (
        <p className="text-muted-foreground">复核：无人工记录</p>
      )}
    </li>
  )
}

function StageSection({
  stage,
  projectId,
  sessionId,
  runId,
  clusterFocus,
  onClearClusterFocus,
}: {
  stage: ProjectRunStage
  projectId: string
  sessionId: string
  runId: string
  clusterFocus?: ClusterFocus | null
  onClearClusterFocus?: () => void
}) {
  return (
    <section className="space-y-3 border-t border-border py-4 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-medium">{stage.label}</h3>
        <ExecutionBadge stage={stage} />
        {stage.updated_at ? (
          <span className="text-xs text-muted-foreground">{timeText(stage.updated_at)}</span>
        ) : null}
        {stage.review ? (
          <span
            className={cn(
              'text-xs',
              stage.review.current ? 'text-foreground' : 'text-muted-foreground',
            )}
          >
            复核：{stage.review.current ? '当前' : '历史'} · {stage.review.status}
            {stage.review.invalidated_reason ? `（${stage.review.invalidated_reason}）` : ''}
          </span>
        ) : null}
      </div>

      {stage.attempts.length === 0 ? (
        <p className="text-xs text-muted-foreground">无阶段尝试记录。</p>
      ) : (
        <ul className="space-y-2">
          {stage.attempts.map((attempt, index) => (
            <AttemptCard key={attempt.attempt_id ?? `${stage.id}-${index}`} attempt={attempt} />
          ))}
        </ul>
      )}

      {stage.reviews.length > 0 ? (
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-muted-foreground">人工复核历史</p>
          <ul className="space-y-1.5">
            {stage.reviews.map((review) => (
              <ReviewLine key={review.review_id} review={review} />
            ))}
          </ul>
        </div>
      ) : null}

      {stage.artifacts.length > 0 ? (
        <div className="space-y-2">
          <p className="text-xs font-medium text-muted-foreground">经校验产物（只读）</p>
          <div className="space-y-2">
            {stage.artifacts.map((artifact) => (
              <RunArtifactViewer
                key={`${artifact.attempt_id ?? stage.id}-${artifact.name}`}
                projectId={projectId}
                sessionId={sessionId}
                runId={runId}
                stage={stage.id}
                attemptId={artifact.attempt_id ?? (stage.id === 'qc' ? 'qc' : '')}
                artifact={artifact}
              />
            ))}
          </div>
        </div>
      ) : null}

      {stage.id === 'cluster' ? (
        <ClusterExplorer
          projectId={projectId}
          sessionId={sessionId}
          runId={runId}
          attempts={stage.attempts}
          focus={clusterFocus}
          onClearFocus={onClearClusterFocus}
        />
      ) : null}
    </section>
  )
}

function RunDetailPanel({
  projectId,
  sessionId,
  runId,
  clusterFocus,
  onClearClusterFocus,
}: {
  projectId: string
  sessionId: string
  runId: string
  clusterFocus?: ClusterFocus | null
  onClearClusterFocus?: () => void
}) {
  const query = useProjectRun(projectId, sessionId, runId)
  if (query.isPending) return <p className="p-4 text-sm text-muted-foreground">读取运行详情…</p>
  if (query.error) {
    return (
      <p role="alert" className="p-4 text-sm text-[color:var(--review)]">
        {query.error instanceof Error ? query.error.message : '无法读取运行详情'}
      </p>
    )
  }
  const detail = query.data as ProjectRunDetail
  return (
    <div className="space-y-3 p-4">
      <header className="space-y-1">
        <div className="flex flex-wrap items-baseline gap-2">
          <h2 className="text-base font-semibold">
            {detail.session.title || '未命名会话'} · {detail.run.run_id}
          </h2>
          {detail.session.archived_at ? (
            <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">
              已归档会话
            </span>
          ) : null}
          <span className="text-xs text-muted-foreground">
            最后活动 {timeText(detail.run.last_activity_at)}
          </span>
        </div>
        <p className="text-xs text-muted-foreground">
          {detail.run.input.name || '输入名称未记录'} · 细胞{' '}
          {detail.run.input.cells ?? '未记录'} · 特征 {detail.run.input.features ?? '未记录'} ·
          revision {detail.run.revision}
        </p>
        <p className="text-xs text-muted-foreground">
          只读视图：不会执行 R、登记输入或产生审批。
        </p>
        {detail.run.input.files.length > 0 ? (
          <p className="text-xs text-muted-foreground">
            输入文件：
            {detail.run.input.files
              .map((file) => `${file.name}（${bytesText(file.bytes)}）`)
              .join('、')}
          </p>
        ) : null}
        {detail.run.input.warnings.length > 0 ? (
          <p className="text-xs text-[color:var(--review)]">
            输入警告：{detail.run.input.warnings.join('；')}
          </p>
        ) : null}
      </header>
      {detail.blocked.length > 0 ? (
        <div
          role="alert"
          className="flex gap-2 rounded-md border border-[color:var(--review)]/40 bg-[color:var(--review)]/10 p-3 text-xs"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>{detail.blocked.join('；')}</span>
        </div>
      ) : null}
      <EvidenceChecklist items={detail.checklist} />
      <div>
        {detail.stages.map((stage) => (
          <StageSection
            key={stage.id}
            stage={stage}
            projectId={projectId}
            sessionId={sessionId}
            runId={runId}
            clusterFocus={clusterFocus}
            onClearClusterFocus={onClearClusterFocus}
          />
        ))}
      </div>
    </div>
  )
}

export function RunsPage() {
  const search = useSearch()
  const params = useMemo(() => new URLSearchParams(search), [search])
  const projectId = params.get('project')
  const sessionId = params.get('session')
  const runId = params.get('run')
  const compare = params.get('compare') === '1'
  const left = parseRunSide(params.get('left'))
  const right = parseRunSide(params.get('right'))
  const clusterFocus = useMemo<ClusterFocus | null>(() => {
    const clusterAttempt = params.get('cluster_attempt')
    const markerAttempt = params.get('marker_attempt')
    const clusterId = params.get('cluster_id')
    if (!clusterAttempt || !markerAttempt || !clusterId) return null
    return {
      cluster_attempt_id: clusterAttempt,
      marker_attempt_id: markerAttempt,
      cluster_id: clusterId,
    }
  }, [params])
  const projectsQuery = useProjects()
  const projects = projectsQuery.data?.projects ?? []
  const project = projects.find((item) => item.id === projectId) ?? null
  const runsQuery = useProjectRuns(projectId)
  const runs = runsQuery.data?.runs ?? []

  const selectProject = (id: string) => {
    navigate('/runs', `project=${encodeURIComponent(id)}`)
  }
  const selectRun = (run: ProjectRunSummary) => {
    navigate(
      '/runs',
      new URLSearchParams({
        project: run.project_id,
        session: run.session_id,
        run: run.run_id,
      }).toString(),
    )
  }
  const toggleCompare = () => {
    if (!projectId) return
    const next = new URLSearchParams({ project: projectId })
    if (!compare) {
      next.set('compare', '1')
      if (sessionId && runId) next.set('left', runSideParam({ sessionId, runId }))
    }
    navigate('/runs', next.toString())
  }
  const updateSide = (side: 'left' | 'right', value: { sessionId: string; runId: string }) => {
    if (!projectId) return
    const next = new URLSearchParams({ project: projectId, compare: '1' })
    const nextLeft = side === 'left' ? value : left
    const nextRight = side === 'right' ? value : right
    if (nextLeft) next.set('left', runSideParam(nextLeft))
    if (nextRight) next.set('right', runSideParam(nextRight))
    navigate('/runs', next.toString())
  }
  const clearClusterFocus = () => {
    if (!clusterFocus || !projectId || !sessionId || !runId) return
    navigate(
      '/runs',
      new URLSearchParams({ project: projectId, session: sessionId, run: runId }).toString(),
    )
  }

  return (
    <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <header className="shrink-0 border-b border-border px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="min-w-0">
            <h1 className="text-base font-semibold">项目运行</h1>
            <p className="text-xs text-muted-foreground">
              跨会话查看历史运行、阶段尝试与人工复核事实；只读，不触发分析。
            </p>
          </div>
          <label className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            项目
            <select
              value={projectId ?? ''}
              onChange={(event) => selectProject(event.target.value)}
              className="h-8 min-w-40 rounded border border-border bg-background px-2 text-xs text-foreground"
            >
              <option value="">选择项目</option>
              {projects.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                  {item.archived_at ? '（已归档）' : ''}
                </option>
              ))}
            </select>
          </label>
          <Button
            size="icon-sm"
            variant="outline"
            aria-label="刷新运行列表"
            onClick={() => void runsQuery.refetch()}
          >
            <RefreshCw className="size-3.5" aria-hidden="true" />
          </Button>
          {projectId ? (
            <Button size="sm" variant="outline" onClick={toggleCompare}>
              {compare ? '退出对比' : '对比运行'}
            </Button>
          ) : null}
        </div>
      </header>

      {!projectId ? (
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <p className="mb-3 text-sm text-muted-foreground">
            选择一个项目查看它的运行；项目列表包含已归档项目。
          </p>
          {projectsQuery.isPending ? (
            <p className="text-sm text-muted-foreground">读取项目…</p>
          ) : projects.length === 0 ? (
            <p className="text-sm text-muted-foreground">还没有项目。先在工作台创建项目。</p>
          ) : (
            <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {projects.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => selectProject(item.id)}
                    className="w-full rounded-md border border-border p-3 text-left hover:bg-muted"
                  >
                    <span className="block truncate text-sm font-medium">{item.label}</span>
                    <span className="text-xs text-muted-foreground">
                      {item.session_count} 个会话
                      {item.archived_at ? ' · 已归档' : ''}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-[minmax(17rem,23rem)_minmax(0,1fr)]">
          <aside className="min-h-0 overflow-y-auto border-b border-border lg:border-b-0 lg:border-r">
            <div className="sticky top-0 z-10 border-b border-border bg-background px-3 py-2">
              <p className="truncate text-sm font-medium">{project?.label ?? '项目不可访问'}</p>
              <p className="text-xs text-muted-foreground">
                {runsQuery.isPending ? '读取运行…' : `${runs.length} 次运行`}
              </p>
            </div>
            {runsQuery.error ? (
              <p role="alert" className="p-3 text-xs text-[color:var(--review)]">
                {runsQuery.error instanceof Error ? runsQuery.error.message : '无法读取运行列表'}
              </p>
            ) : null}
            {!runsQuery.isPending && runs.length === 0 ? (
              <p className="p-3 text-xs text-muted-foreground">
                该项目还没有可读取的 QC 运行。完成 QC 后会出现在这里。
              </p>
            ) : null}
            <ul className="divide-y divide-border">
              {runs.map((run) => {
                const active = run.session_id === sessionId && run.run_id === runId
                return (
                  <li key={`${run.session_id}/${run.run_id}`}>
                    <button
                      type="button"
                      onClick={() => selectRun(run)}
                      className={cn(
                        'w-full space-y-1 px-3 py-2.5 text-left hover:bg-muted',
                        active && 'bg-accent',
                      )}
                    >
                      <span className="flex items-center gap-2">
                        <span className="truncate text-sm">
                          {run.session_title || '未命名会话'}
                        </span>
                        {run.session_archived_at ? (
                          <span className="rounded bg-muted px-1 text-[10px] text-muted-foreground">
                            已归档
                          </span>
                        ) : null}
                      </span>
                      <span className="block truncate font-mono text-[11px] text-muted-foreground">
                        {run.run_id}
                      </span>
                      <span className="block text-[11px] text-muted-foreground">
                        {timeText(run.last_activity_at)} · 细胞 {run.input.cells ?? '未记录'}
                      </span>
                      <span className="flex flex-wrap gap-1 pt-0.5">
                        {run.stages.map((stage) => (
                          <StatusBadge key={stage.id} status={stage.status} />
                        ))}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </aside>
          <section className="min-h-0 overflow-y-auto">
            {projectId && !project && !projectsQuery.isPending ? (
              <div className="p-4">
                <p role="alert" className="text-sm text-[color:var(--review)]">
                  项目不存在或无权访问；请从左侧重新选择。
                </p>
              </div>
            ) : compare && projectId ? (
              <RunComparison
                projectId={projectId}
                runs={runs}
                left={left}
                right={right}
                onChange={updateSide}
              />
            ) : sessionId && runId ? (
              <RunDetailPanel
                key={`${projectId}/${sessionId}/${runId}`}
                projectId={projectId}
                sessionId={sessionId}
                runId={runId}
                clusterFocus={clusterFocus}
                onClearClusterFocus={clearClusterFocus}
              />
            ) : (
              <div className="p-4 text-sm text-muted-foreground">
                从左侧选择一次运行，查看阶段状态、尝试、复核历史与经校验产物。
              </div>
            )}
          </section>
        </div>
      )}
    </main>
  )
}
