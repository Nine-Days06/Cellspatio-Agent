import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, FileImage, FileText, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ClusterExplorer } from '@/components/ClusterExplorer'
import { fetchProjectRunArtifact } from '@/lib/api'
import { navigate, useSearch } from '@/lib/navigation'
import { useProjectRun, useProjectRuns, useProjects } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type {
  ProjectRunDetail,
  ProjectRunStage,
  ProjectRunSummary,
  RunArtifact,
  RunAttempt,
  RunReviewRecord,
  StageStatus,
} from '@/lib/types'

const STATUS_LABEL: Record<StageStatus, string> = {
  unknown: '未知',
  pending: '未开始',
  blocked: '受阻',
  running: '运行中',
  review: '待审',
  done: '完成',
  failed: '失败',
}

const STATUS_CLASS: Record<StageStatus, string> = {
  unknown: 'bg-muted text-muted-foreground',
  pending: 'bg-muted text-muted-foreground',
  blocked: 'bg-muted text-muted-foreground',
  running: 'bg-[color:var(--review)]/15 text-[color:var(--review)]',
  review: 'bg-[color:var(--review)]/15 text-[color:var(--review)]',
  done: 'bg-primary/10 text-primary',
  failed: 'bg-destructive/10 text-destructive',
}

function timeText(value: string | null): string {
  if (!value) return '时间未记录'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

function bytesText(value: number | null): string {
  if (value === null) return '大小未记录'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(1)} MB`
}

function jsonText(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? ''
}

function StatusBadge({ status }: { status: StageStatus }) {
  return (
    <span className={cn('rounded-full px-2 py-0.5 text-[11px]', STATUS_CLASS[status])}>
      {STATUS_LABEL[status]}
    </span>
  )
}

function ExecutionBadge({ stage }: { stage: ProjectRunStage }) {
  switch (stage.execution_status) {
    case 'interrupted':
      return (
        <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-[11px] text-destructive">
          已中断
        </span>
      )
    case 'running':
    case 'failed':
      return <StatusBadge status={stage.execution_status} />
    case 'completed':
    case 'succeeded':
      return <StatusBadge status="done" />
    default:
      return <StatusBadge status={stage.status} />
  }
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

function ArtifactViewer({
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

function StageSection({
  stage,
  projectId,
  sessionId,
  runId,
}: {
  stage: ProjectRunStage
  projectId: string
  sessionId: string
  runId: string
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
              <ArtifactViewer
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
        />
      ) : null}
    </section>
  )
}

function RunDetailPanel({
  projectId,
  sessionId,
  runId,
}: {
  projectId: string
  sessionId: string
  runId: string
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
      <div>
        {detail.stages.map((stage) => (
          <StageSection
            key={stage.id}
            stage={stage}
            projectId={projectId}
            sessionId={sessionId}
            runId={runId}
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
            ) : sessionId && runId ? (
              <RunDetailPanel
                key={`${projectId}/${sessionId}/${runId}`}
                projectId={projectId}
                sessionId={sessionId}
                runId={runId}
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
