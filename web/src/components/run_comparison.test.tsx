import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { RunsPage } from '@/pages/RunsPage'
import type { ProjectRunDetail } from '@/lib/types'

const state = vi.hoisted(() => ({
  details: {} as Record<string, ProjectRunDetail>,
  runs: [] as unknown[],
}))

const runs: unknown[] = [
  {
    project_id: 'p1',
    session_id: 's1',
    session_title: '会话一',
    session_archived_at: null,
    run_id: 'r1',
    revision: 1,
    last_activity_at: null,
    input: input('a'),
    stages: [],
  },
  {
    project_id: 'p1',
    session_id: 's2',
    session_title: '会话二',
    session_archived_at: null,
    run_id: 'r2',
    revision: 1,
    last_activity_at: null,
    input: input('b'),
    stages: [],
  },
]
state.runs = runs

vi.mock('@/lib/queries', () => ({
  useProjects: () => ({
    data: { projects: [{ id: 'p1', label: '项目一', session_count: 2, archived_at: null }] },
    isPending: false,
  }),
  useProjectRuns: () => ({ data: { runs: state.runs }, isPending: false, error: null, refetch: vi.fn() }),
  useProjectRun: (_projectId: string, sessionId: string, runId: string) => {
    const detail = state.details[`${sessionId}/${runId}`]
    return detail
      ? { data: detail, isPending: false, error: null }
      : { data: undefined, isPending: false, error: new Error('运行不在该项目或不存在') }
  },
}))

vi.mock('@/lib/api', () => ({ fetchProjectRunArtifact: vi.fn() }))

function input(sha: string) {
  return {
    name: 'counts.mtx',
    cells: 10,
    features: 20,
    zero_count_cells: 0,
    warnings: [],
    files: [{ name: 'counts.mtx', bytes: 100, sha256: sha }],
  }
}

function detail(sha: string, extra: Partial<ProjectRunDetail> = {}): ProjectRunDetail {
  return {
    project: { id: 'p1', label: '项目一', archived_at: null },
    session: { id: 's1', title: '会话一', archived_at: null },
    run: {
      project_id: 'p1',
      session_id: 's1',
      session_title: '会话一',
      session_archived_at: null,
      run_id: 'r1',
      revision: 1,
      last_activity_at: null,
      input: input(sha),
      stages: [],
    },
    stages: [
      {
        id: 'filter',
        label: '过滤',
        status: 'done',
        updated_at: null,
        execution_status: 'completed',
        review: null,
        attempts: [
          {
            status: 'completed',
            created_at: '2026-01-01T00:00:00',
            finished_at: null,
            tool_version: 'v1',
            parameters: { n_feature_min: 200 },
            missing: [],
            result: { cells: 10, features: 20 },
            review: null,
          },
        ],
        reviews: [],
        artifacts: [],
      },
      {
        id: 'pca',
        label: 'PCA',
        status: 'done',
        updated_at: null,
        execution_status: 'completed',
        review: null,
        attempts: [
          {
            attempt_id: 'pca-1',
            status: 'completed',
            created_at: '2026-01-01T00:00:00',
            finished_at: null,
            tool_version: 'v1',
            parameters: {},
            missing: [],
            result: { actual_pcs: 30 },
            review: null,
          },
        ],
        reviews: [],
        artifacts: [
          {
            name: 'pca_diagnostics.png',
            kind: 'image',
            bytes: 10,
            sha256: 'x',
            registered: true,
            attempt_id: 'pca-1',
          },
        ],
      },
      {
        id: 'cluster',
        label: '聚类',
        status: 'done',
        updated_at: null,
        execution_status: 'completed',
        review: null,
        attempts: [],
        reviews: [],
        artifacts: [
          {
            name: 'umap_clusters.png',
            kind: 'image',
            bytes: null,
            sha256: null,
            registered: false,
            attempt_id: 'cluster-1',
          },
        ],
      },
    ],
    checklist: [],
    blocked: [],
    readonly: true,
    ...extra,
  }
}

afterEach(() => {
  window.history.replaceState({}, '', '/')
  state.details = {}
})

describe('RunComparison', () => {
  it('enters compare mode from the run workbench and selects two runs', async () => {
    window.history.replaceState({}, '', '/runs?project=p1&session=s1&run=r1')
    state.details = { 's1/r1': detail('a'), 's2/r2': detail('b') }
    render(<RunsPage />)

    fireEvent.click(screen.getByRole('button', { name: '对比运行' }))

    await waitFor(() =>
      expect(window.location.search).toContain('compare=1'),
    )
    expect(window.location.search).toContain('left=s1%2Fr1')
    fireEvent.change(screen.getByLabelText('右侧'), { target: { value: 's2/r2' } })

    await waitFor(() => expect(window.location.search).toContain('right=s2%2Fr2'))
    expect(window.location.search).toContain('left=s1%2Fr1')
  })

  it('compares metrics only when input identity matches', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    state.details = { 's1/r1': detail('a'), 's2/r2': detail('a') }
    render(<RunsPage />)

    expect(screen.getByText(/同源输入/)).toBeInTheDocument()
    expect(screen.getByText('参数与可比指标')).toBeInTheDocument()
    expect(screen.getAllByText('保留细胞数').length).toBeGreaterThan(0)
  })

  it('refuses to compare metrics when inputs differ and says why', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    state.details = { 's1/r1': detail('a'), 's2/r2': detail('b') }
    render(<RunsPage />)

    expect(screen.getByText('输入内容不同，不并排比较指标。')).toBeInTheDocument()
    expect(screen.queryByText('参数与可比指标')).not.toBeInTheDocument()
  })

  it('keeps execution and review status on separate lines', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    const left = detail('a')
    left.stages = [
      {
        ...left.stages[0],
        execution_status: 'failed',
        review: {
          status: 'accepted',
          current: true,
          reason: null,
          created_at: null,
          invalidated_reason: null,
        },
      },
    ]
    state.details = { 's1/r1': left, 's2/r2': detail('a') }
    render(<RunsPage />)

    expect(screen.getByText('执行：失败')).toBeInTheDocument()
    expect(screen.getAllByText(/复核：当前 · 接受/).length).toBeGreaterThan(0)
    expect(screen.queryByText('执行：待审')).not.toBeInTheDocument()
  })

  it('shows only registered diagnostics and marks missing images as unusable', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    state.details = { 's1/r1': detail('a'), 's2/r2': detail('a') }
    render(<RunsPage />)

    expect(screen.getAllByText('pca_diagnostics.png').length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: '按需打开' }).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/未登记产物，不能用于复核/).length).toBeGreaterThan(0)
  })

  it('refuses a run from another project instead of falling back to another run', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s9/r9')
    state.details = { 's1/r1': detail('a') }
    render(<RunsPage />)

    expect(screen.getByRole('alert')).toHaveTextContent('运行不在该项目或不存在')
  })

  it('refuses to compare a run with itself', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s1/r1')
    state.details = { 's1/r1': detail('a') }
    render(<RunsPage />)

    expect(screen.getByRole('alert')).toHaveTextContent('左右选择了同一次运行')
  })

  it('says the input cannot be verified when file identity is missing', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    const left = detail('a')
    left.run.input = { ...left.run.input, files: [] }
    state.details = { 's1/r1': left, 's2/r2': detail('a') }
    render(<RunsPage />)

    expect(screen.getByText('无法核验输入是否同源，不并排比较指标。')).toBeInTheDocument()
    expect(screen.queryByText('参数与可比指标')).not.toBeInTheDocument()
  })

  it('still opens the last registered diagnostic when a newer attempt failed', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    const left = detail('a')
    left.stages = left.stages.map((stage) =>
      stage.id === 'pca'
        ? {
            ...stage,
            attempts: [
              ...stage.attempts,
              {
                attempt_id: 'pca-2',
                status: 'failed',
                created_at: '2026-01-02T00:00:00',
                finished_at: null,
                tool_version: 'v1',
                parameters: {},
                missing: [],
                result: null,
                review: null,
              },
            ],
            artifacts: [
              ...stage.artifacts,
              {
                name: 'pca_diagnostics.png',
                kind: 'image' as const,
                bytes: null,
                sha256: null,
                registered: false,
                attempt_id: 'pca-2',
              },
            ],
          }
        : stage,
    )
    state.details = { 's1/r1': left, 's2/r2': detail('a') }
    render(<RunsPage />)

    expect(screen.getAllByText('pca_diagnostics.png').length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: '按需打开' }).length).toBeGreaterThan(0)
  })

  it('keeps both tool versions visible when definitions differ', () => {
    window.history.replaceState({}, '', '/runs?project=p1&compare=1&left=s1/r1&right=s2/r2')
    const right = detail('a')
    right.stages = right.stages.map((stage) =>
      stage.id === 'filter'
        ? {
            ...stage,
            attempts: stage.attempts.map((attempt) => ({ ...attempt, tool_version: 'v2' })),
          }
        : stage,
    )
    state.details = { 's1/r1': detail('a'), 's2/r2': right }
    render(<RunsPage />)

    expect(screen.getByText(/工具\/协议：左 v1 · 右 v2/)).toBeInTheDocument()
    expect(screen.getAllByText('不可比').length).toBeGreaterThan(0)
  })
})
