import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { RunsPage } from '@/pages/RunsPage'
import type { ProjectRunDetail } from '@/lib/types'

const state = vi.hoisted(() => ({ detail: null as ProjectRunDetail | null }))

vi.mock('@/lib/queries', () => ({
  useProjects: () => ({
    data: { projects: [{ id: 'p1', label: '项目一', session_count: 0, archived_at: null }] },
    isPending: false,
  }),
  useProjectRuns: () => ({ data: { runs: [] }, isPending: false, error: null, refetch: vi.fn() }),
  useProjectRun: () =>
    state.detail
      ? { data: state.detail, isPending: false, error: null }
      : { data: undefined, isPending: true, error: null },
}))

vi.mock('@/lib/api', () => ({
  fetchProjectRunArtifact: vi.fn(),
}))

afterEach(() => {
  window.history.replaceState({}, '', '/')
  state.detail = null
})

describe('RunsPage', () => {
  it('从项目卡片切换到带查询串的运行清单，刷新后仍可定位', async () => {
    window.history.replaceState({}, '', '/runs')
    render(<RunsPage />)

    fireEvent.click(screen.getByRole('button', { name: /项目一/ }))

    await waitFor(() => expect(window.location.search).toBe('?project=p1'))
    expect(screen.getByText('该项目还没有可读取的 QC 运行。完成 QC 后会出现在这里。')).toBeInTheDocument()
  })

  it('详情显示未登记产物且不能打开', () => {
    state.detail = {
      project: { id: 'p1', label: '项目一', archived_at: null },
      session: { id: 's1', title: '会话一', archived_at: null },
      run: {
        project_id: 'p1',
        session_id: 's1',
        session_title: '会话一',
        session_archived_at: null,
        run_id: 'run-1',
        revision: 1,
        last_activity_at: null,
        input: {
          name: 'input.h5ad',
          cells: 10,
          features: 20,
          zero_count_cells: 0,
          warnings: [],
          files: [],
        },
        stages: [],
      },
      stages: [
        {
          id: 'pca',
          label: 'PCA',
          status: 'review',
          updated_at: null,
          execution_status: 'failed',
          review: null,
          attempts: [],
          reviews: [],
          artifacts: [
            {
              name: 'summary.json',
              kind: 'record',
              bytes: null,
              sha256: null,
              registered: false,
            },
          ],
        },
      ],
      checklist: [
        {
          id: 'cluster',
          label: '聚类复核',
          status: 'invalidated',
          detail: '人工复核已失效；仅作历史。',
          sources: [{ stage: 'cluster', attempt_id: 'cluster-1' }],
        },
        {
          id: 'background',
          label: '研究背景',
          status: 'missing',
          detail: '资料不足：缺少物种、组织、实验设计。',
          sources: [],
        },
      ],
      blocked: [],
      readonly: true,
    }
    window.history.replaceState({}, '', '/runs?project=p1&session=s1&run=run-1')
    render(<RunsPage />)

    expect(screen.getByText('summary.json')).toBeInTheDocument()
    expect(screen.getByText('未登记/缺失')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '按需打开' })).toBeDisabled()
    expect(screen.getByText('失败')).toBeInTheDocument()
    expect(screen.queryByText('待审')).not.toBeInTheDocument()
    expect(screen.getByText('证据检查清单')).toBeInTheDocument()
    expect(screen.getByText('已失效')).toBeInTheDocument()
    expect(screen.getByText('资料不足：缺少物种、组织、实验设计。')).toBeInTheDocument()
    expect(screen.getByText('来源：cluster/cluster-1')).toBeInTheDocument()
  })
})
