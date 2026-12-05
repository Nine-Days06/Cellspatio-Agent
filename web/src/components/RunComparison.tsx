import { AlertTriangle, FileImage } from 'lucide-react'

import { RunArtifactViewer, bytesText, timeText } from '@/components/RunArtifactViewer'
import { useProjectRun } from '@/lib/queries'
import {
  compareInputIdentity,
  comparisonGroups,
  parseRunSide,
  selectedAttempt,
  type RunSide,
} from '@/lib/runComparison'
import { executionStatusLabel } from '@/lib/stageLabels'
import { cn } from '@/lib/utils'
import type { ProjectRunDetail, ProjectRunSummary } from '@/lib/types'

const DIAGNOSTICS = [
  { stage: 'qc', label: 'QC', name: 'qc.png' },
  { stage: 'pca', label: 'PCA', name: 'pca_diagnostics.png' },
  { stage: 'cluster', label: '聚类 UMAP', name: 'umap_clusters.png' },
] as const

const REVIEW_STATUS_LABEL: Record<string, string> = {
  accepted: '接受',
  approved: '接受',
  rejected: '拒绝',
  invalidated: '已失效',
}

function reviewStatusLabel(status: string): string {
  return REVIEW_STATUS_LABEL[status] ?? status
}

function sideKey(side: RunSide | null): string {
  return side ? `${side.sessionId}/${side.runId}` : ''
}

function SideSelect({
  label,
  side,
  runs,
  onChange,
}: {
  label: string
  side: RunSide | null
  runs: ProjectRunSummary[]
  onChange: (side: RunSide) => void
}) {
  return (
    <label className="flex items-center gap-2 text-xs text-muted-foreground">
      {label}
      <select
        value={sideKey(side)}
        onChange={(event) => {
          const parsed = parseRunSide(event.target.value)
          if (parsed) onChange(parsed)
        }}
        className="h-8 min-w-0 max-w-56 rounded border border-border bg-background px-2 text-xs text-foreground"
      >
        <option value="">选择运行</option>
        {runs.map((run) => (
          <option
            key={`${run.session_id}/${run.run_id}`}
            value={`${run.session_id}/${run.run_id}`}
          >
            {run.session_title || '未命名会话'} · {run.run_id}
          </option>
        ))}
      </select>
    </label>
  )
}

function IdentityCard({ detail, side }: { detail: ProjectRunDetail; side: string }) {
  return (
    <div className="space-y-1 rounded-md border border-border p-3">
      <p className="text-xs text-muted-foreground">{side}</p>
      <p className="truncate text-sm font-medium">
        {detail.session.title || '未命名会话'} · {detail.run.run_id}
      </p>
      <p className="text-xs text-muted-foreground">
        最后活动 {timeText(detail.run.last_activity_at)} · revision {detail.run.revision}
      </p>
      <p className="text-xs text-muted-foreground">
        {detail.run.input.name || '输入名称未记录'} · 细胞{' '}
        {detail.run.input.cells ?? '未记录'} · 特征 {detail.run.input.features ?? '未记录'}
      </p>
      {detail.run.input.files.length > 0 ? (
        <ul className="space-y-0.5 text-[11px] text-muted-foreground">
          {detail.run.input.files.map((file) => (
            <li key={file.name} className="break-all font-mono">
              {file.name} · {bytesText(file.bytes)} ·{' '}
              {file.sha256 ?? 'sha256 未记录'}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[11px] text-muted-foreground">输入文件身份未记录。</p>
      )}
      {detail.run.input.warnings.length > 0 ? (
        <p className="text-[11px] text-[color:var(--review)]">
          输入警告：{detail.run.input.warnings.join('；')}
        </p>
      ) : null}
    </div>
  )
}

function MetricsTable({ left, right }: { left: ProjectRunDetail; right: ProjectRunDetail }) {
  const groups = comparisonGroups(left, right)
  if (groups.length === 0) {
    return <p className="text-xs text-muted-foreground">两侧都还没有可并排的阶段事实。</p>
  }
  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const incomparable = group.rows.some((row) =>
          ['incomparable', 'missing', 'unknown'].includes(row.state),
        )
        return (
          <section key={group.id} className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-xs font-medium">{group.label}</h4>
              <span className="text-[11px] text-muted-foreground">
                工具/协议：左 {group.leftToolVersion ?? '未记录'} · 右{' '}
                {group.rightToolVersion ?? '未记录'}
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">
              左尝试 {group.leftAttempt ?? '未记录'} · 右尝试 {group.rightAttempt ?? '未记录'}
            </p>
            {group.definitionNote ? (
              <p className="text-[11px] text-[color:var(--review)]">{group.definitionNote}</p>
            ) : null}
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="py-1 pr-2 font-normal">指标</th>
                  <th className="py-1 pr-2 font-normal">左侧</th>
                  <th className="py-1 pr-2 font-normal">右侧</th>
                  <th className="py-1 font-normal">状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {group.rows.map((row) => (
                  <tr key={row.label}>
                    <td className="py-1 pr-2 text-muted-foreground">{row.label}</td>
                    <td className="py-1 pr-2 font-mono">{row.left ?? '未记录'}</td>
                    <td className="py-1 pr-2 font-mono">{row.right ?? '未记录'}</td>
                    <td className="py-1">
                      {row.state === 'missing' ? (
                        <span className="text-[color:var(--review)]">缺失</span>
                      ) : row.state === 'unknown' ? (
                        <span className="text-[color:var(--review)]">无法核验</span>
                      ) : row.state === 'incomparable' ? (
                        <span className="text-[color:var(--review)]">不可比</span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {incomparable ? (
              <p className="text-[11px] text-[color:var(--review)]">
                工具或协议版本不同、或值未记录时保留双方事实，但不据此判定优劣。
              </p>
            ) : null}
          </section>
        )
      })}
    </div>
  )
}

function DiagnosticColumn({ side, detail }: { side: '左侧' | '右侧'; detail: ProjectRunDetail }) {
  const items = DIAGNOSTICS.flatMap((spec) => {
    const stage = detail.stages.find((item) => item.id === spec.stage)
    if (!stage) return []
    const attemptId = stage.id === 'qc' ? 'qc' : selectedAttempt(stage)?.attempt_id
    const registered = stage.artifacts.find(
      (item) =>
        item.name === spec.name &&
        item.registered &&
        (stage.id === 'qc' || item.attempt_id === attemptId),
    )
    const artifact = registered ?? {
      name: spec.name,
      kind: 'image' as const,
      bytes: null,
      sha256: null,
      registered: false,
      attempt_id: attemptId,
    }
    return [{ spec, stage, artifact }]
  })
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">
        {side} · {detail.run.run_id}
      </p>
      {items.length === 0 ? (
        <p className="text-xs text-muted-foreground">没有可对照的阶段诊断记录。</p>
      ) : (
        items.map(({ spec, stage, artifact }) => (
          <div
            key={`${detail.session.id}/${detail.run.run_id}/${stage.id}/${artifact.attempt_id}/${artifact.name}`}
            className="space-y-1"
          >
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <FileImage className="size-3.5" aria-hidden="true" />
              {spec.label} · {spec.name}
            </p>
            <RunArtifactViewer
              projectId={detail.project.id}
              sessionId={detail.session.id}
              runId={detail.run.run_id}
              stage={stage.id}
              attemptId={artifact.attempt_id ?? ''}
              artifact={artifact}
            />
          </div>
        ))
      )}
    </div>
  )
}

function ReviewColumn({ side, detail }: { side: '左侧' | '右侧'; detail: ProjectRunDetail }) {
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">
        {side} · {detail.run.run_id}
      </p>
      <ul className="space-y-1.5 text-xs">
        {detail.stages.map((stage) => (
          <li key={stage.id} className="rounded border border-border px-2 py-1.5">
            <span className="font-medium">{stage.label}</span>
            <p className="text-muted-foreground">
              执行：{executionStatusLabel(stage.execution_status, stage.status)}
            </p>
            <p className={cn(stage.review ? 'text-foreground' : 'text-muted-foreground')}>
              {stage.review
                ? `复核：${stage.review.current ? '当前' : '历史'} · ${reviewStatusLabel(stage.review.status)}`
                : '复核：无人工记录'}
            </p>
            {stage.review?.invalidated_reason ? (
              <p className="mt-1 text-[11px] text-[color:var(--review)]">
                失效：{stage.review.invalidated_reason}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

export function RunComparison({
  projectId,
  runs,
  left,
  right,
  onChange,
}: {
  projectId: string
  runs: ProjectRunSummary[]
  left: RunSide | null
  right: RunSide | null
  onChange: (side: 'left' | 'right', value: RunSide) => void
}) {
  const leftQuery = useProjectRun(projectId, left?.sessionId ?? null, left?.runId ?? null)
  const rightQuery = useProjectRun(projectId, right?.sessionId ?? null, right?.runId ?? null)
  const same = Boolean(left && right && sideKey(left) === sideKey(right))
  const leftDetail = leftQuery.data
  const rightDetail = rightQuery.data
  const verdict =
    leftDetail && rightDetail
      ? compareInputIdentity(leftDetail.run.input, rightDetail.run.input)
      : null

  return (
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-base font-semibold">并排核对运行</h2>
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <SideSelect
            label="左侧"
            side={left}
            runs={runs}
            onChange={(value) => onChange('left', value)}
          />
          <SideSelect
            label="右侧"
            side={right}
            runs={runs}
            onChange={(value) => onChange('right', value)}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        只读核对：不执行 R、不登记输入、不改变复核状态；同一次运行不能与自身并排。
      </p>

      {!left || !right ? (
        <p className="text-sm text-muted-foreground">
          选择两条已有运行开始核对；切换任意一侧不会改变另一侧。
        </p>
      ) : same ? (
        <p
          role="alert"
          className="rounded border border-[color:var(--review)]/40 bg-[color:var(--review)]/10 p-3 text-xs"
        >
          左右选择了同一次运行，请替换其中一侧。
        </p>
      ) : leftQuery.error || rightQuery.error ? (
        <p role="alert" className="text-xs text-[color:var(--review)]">
          {leftQuery.error instanceof Error
            ? leftQuery.error.message
            : rightQuery.error instanceof Error
              ? rightQuery.error.message
              : '无法读取运行详情'}
        </p>
      ) : leftQuery.isPending || rightQuery.isPending || !leftDetail || !rightDetail ? (
        <p className="text-sm text-muted-foreground">读取两侧运行详情…</p>
      ) : (
        <>
          <div className="grid gap-3 lg:grid-cols-2">
            <IdentityCard detail={leftDetail} side="左侧" />
            <IdentityCard detail={rightDetail} side="右侧" />
          </div>
          {verdict?.status === 'same' ? (
            <p className="rounded border border-primary/30 bg-primary/5 p-3 text-xs text-primary">
              同源输入：两侧输入文件按字节数与 sha256 一致，可并排比较指标。
            </p>
          ) : (
            <div className="flex gap-2 rounded-md border border-[color:var(--review)]/40 bg-[color:var(--review)]/10 p-3 text-xs">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div>
                <p className="font-medium">
                  {verdict?.status === 'unknown'
                    ? '无法核验输入是否同源，不并排比较指标。'
                    : '输入内容不同，不并排比较指标。'}
                </p>
                <p className="mt-1 text-muted-foreground">{verdict?.reason}</p>
              </div>
            </div>
          )}
          {verdict?.status === 'same' ? (
            <section className="space-y-2">
              <h3 className="text-sm font-medium">参数与可比指标</h3>
              <MetricsTable left={leftDetail} right={rightDetail} />
            </section>
          ) : null}
          <section className="space-y-2">
            <h3 className="text-sm font-medium">静态诊断对照</h3>
            <div className="grid gap-4 lg:grid-cols-2">
              <DiagnosticColumn side="左侧" detail={leftDetail} />
              <DiagnosticColumn side="右侧" detail={rightDetail} />
            </div>
          </section>
          <section className="space-y-2">
            <h3 className="text-sm font-medium">执行与复核状态</h3>
            <div className="grid gap-4 lg:grid-cols-2">
              <ReviewColumn side="左侧" detail={leftDetail} />
              <ReviewColumn side="右侧" detail={rightDetail} />
            </div>
          </section>
        </>
      )}
    </div>
  )
}
