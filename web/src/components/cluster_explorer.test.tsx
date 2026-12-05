import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ClusterExplorer } from '@/components/ClusterExplorer'
import type { MarkerState, ProjectRunUmap, RunAttempt } from '@/lib/types'

const state = vi.hoisted(() => ({
  umap: null as ProjectRunUmap | null,
  markers: null as MarkerState | null,
  calls: [] as string[],
  candidateClusters: [] as (string | null | undefined)[],
  candidateCalls: [] as string[],
}))

vi.mock('@/lib/api', () => ({
  fetchProjectRunUmap: vi.fn(async (_p: string, _s: string, _r: string, attempt: string) => {
    state.calls.push(attempt)
    return { ...state.umap!, attempt_id: attempt }
  }),
  fetchMarkers: vi.fn(async () => state.markers),
  fetchClusterCandidates: vi.fn(async (_p: string, _s: string, _r: string, attempt: string) => {
    state.candidateCalls.push(attempt)
    return {
      run_id: 'run-1',
      revision: 3,
      attempt_id: attempt,
      marker_attempt_id: 'm1',
      cluster_id: '0',
      status: 'completed',
      blocked: [],
      review: { review_id: 'r1', decision: 'accepted', reason: 'x', created_at: '' },
      markers: [{ symbol: 'A', avg_log2FC: 1 }],
      candidates: [
        {
          cell_type: 'T cell',
          ontology: ['CL:0000084'],
          matched_markers: ['A'],
          tissues: ['blood'],
          pmids: ['1'],
          applicable: 'yes',
          evidence: [
            {
              evidence_id: 'E1',
              title: 'T cell markers',
              year: 2020,
              url: null,
              source_id: 's1',
              evidence_key: 'k1',
              relation: 'support',
            },
          ],
        },
      ],
      notes: ['文献检索未启用；候选只有本地标志物条目'],
      evidence_version: 'v1',
      unknown: false,
    }
  }),
  fetchClusterAnnotations: vi.fn(async () => ({
    run_id: 'run-1',
    cluster_attempt_id: 'a1',
    annotations: [
      {
        annotation_id: 'n1',
        cluster_id: '0',
        kind: 'label',
        label: 'T cell',
        reason: '标志物与组织相符',
        created_at: '2026-01-01T00:00:00',
        marker_attempt_id: 'm1',
        marker_review_id: 'r1',
        evidence_version: 'v1',
        current: false,
        invalidated_reason: '人工复核已被更新',
      },
    ],
  })),
  recordClusterAnnotation: vi.fn(async () => ({
    annotation: {
      annotation_id: 'n2',
      cluster_id: '0',
      kind: 'label',
      label: 'T cell',
      reason: '标志物与组织相符',
      created_at: '2026-01-02T00:00:00',
      marker_attempt_id: 'm1',
      marker_review_id: 'r1',
      evidence_version: 'v1',
      current: true,
      invalidated_reason: null,
    },
  })),
  fetchMarkerCandidates: vi.fn(async (_source: unknown, attempt: string, offset: number, cluster?: string | null) => {
    state.candidateClusters.push(cluster)
    return {
      attempt_id: attempt,
      binding_sha256: 'b',
      scientific_status: 'unreviewed',
      total: 1,
      offset,
      limit: 100,
      rows: [
        {
          cluster_id: cluster ?? '0',
          feature_key: 'A',
          feature_id: 'A',
          symbol: 'A',
          p_val: 0.1,
          avg_log2FC: 1,
          'pct.1': 0.5,
          'pct.2': 0.1,
          p_val_adj: 0.2,
        },
      ],
    }
  }),
  fetchProjectRunArtifact: vi.fn(),
}))

type Handler = (event: { points?: { customdata?: unknown }[] }) => void
const plot = vi.hoisted(() => ({ handlers: [] as Handler[] }))

vi.mock('plotly.js-dist-min', () => ({
  get default() {
    return {
      newPlot: vi.fn(async () => ({
        on: (_event: string, handler: Handler) => plot.handlers.push(handler),
        purge: vi.fn(),
      })),
      react: vi.fn(async () => undefined),
    }
  },
}))

const umap: ProjectRunUmap = {
  run_id: 'run-1',
  attempt_id: 'a1',
  pca_attempt_id: 'p1',
  filter_attempt_id: 'f1',
  status: 'completed',
  blocked: [],
  cells: 4,
  clusters: 2,
  points: [
    { x: 0, y: 0, cluster_id: '0' },
    { x: 1, y: 1, cluster_id: '0' },
    { x: 2, y: 2, cluster_id: '1' },
    { x: 3, y: 3, cluster_id: '1' },
  ],
  cluster_sizes: [
    { cluster_id: '0', cells: 2, proportion: 0.5 },
    { cluster_id: '1', cells: 2, proportion: 0.5 },
  ],
}

const attempts: RunAttempt[] = [
  {
    attempt_id: 'a1',
    status: 'completed',
    created_at: '2026-01-01T00:00:00',
    finished_at: null,
    tool_version: '1.0.0',
    parameters: {},
    missing: [],
    result: {},
    review: null,
  },
  {
    attempt_id: 'a2',
    status: 'completed',
    created_at: '2026-01-02T00:00:00',
    finished_at: null,
    tool_version: '1.0.0',
    parameters: {},
    missing: [],
    result: {},
    review: null,
  },
]

const markers: MarkerState = {
  run_id: 'run-1',
  cluster_attempt_id: 'a1',
  revision: 3,
  stage: 'marker_review',
  scientific_status: 'unreviewed',
  binding_sha256: 'b',
  review: null,
  protocol: {},
  tool_version: '1.0.0',
  blocked: [],
  cluster_review: {
    run_id: 'run-1',
    cluster_attempt_id: 'a1',
    record_version: 'v1',
    revision: 3,
    stage: 'cluster_review',
    scientific_status: 'unreviewed',
    binding_sha256: 'b',
    evidence: null,
    blocked: [],
    current: null,
    history: [],
    latest_decision: {
      decision: 'accepted',
      reason: 'x',
      created_at: '2026-01-01T00:00:00',
      source_revision: 1,
      invalidated_reason: '来源已变化',
    },
  },
  attempts: [
    {
      attempt_id: 'm1',
      review_id: 'r1',
      binding_sha256: 'b',
      status: 'completed',
      created_at: '2026-01-01T00:00:00',
      finished_at: null,
      source_revision: 1,
      claim_revision: 1,
      invalidated_reason: null,
      error: null,
      review: {
        decision: 'rejected',
        reason: 'y',
        created_at: '2026-01-01T00:00:00',
        source_revision: 1,
        invalidated_reason: null,
      },
      result: null,
    },
  ],
}

function renderExplorer() {
  return render(
    <ClusterExplorer projectId="p1" sessionId="s1" runId="run-1" attempts={attempts} />,
  )
}

describe('ClusterExplorer', () => {
  it('键盘簇列表与图上点选得到同一簇，清除后回到全图', async () => {
    state.umap = umap
    state.markers = markers
    plot.handlers = []
    renderExplorer()

    fireEvent.click(await screen.findByRole('button', { name: /簇 0/ }))
    expect(screen.getByRole('status', { name: '选择摘要' })).toHaveTextContent('已选簇 0 · 2 细胞 · 占比 50.0%')

    await waitFor(() => expect(plot.handlers).toHaveLength(1))
    plot.handlers[0]({ points: [{ customdata: '1' }] })
    await waitFor(() => expect(screen.getByRole('status', { name: '选择摘要' })).toHaveTextContent('已选簇 1'))

    fireEvent.click(screen.getByRole('button', { name: '清除选择' }))
    expect(screen.getByRole('status', { name: '选择摘要' })).toHaveTextContent('全图 · 4 细胞 · 2 簇')
  })

  it('切换聚类尝试清空选择并重新读取该尝试坐标', async () => {
    state.umap = umap
    state.markers = markers
    state.calls = []
    state.candidateClusters = []
    plot.handlers = []
    renderExplorer()

    fireEvent.click(await screen.findByRole('button', { name: /簇 0/ }))
    expect(screen.getByRole('status', { name: '选择摘要' })).toHaveTextContent('已选簇 0')

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'a2' } })

    await waitFor(() => expect(state.calls).toContain('a2'))
    await waitFor(() => expect(screen.getByRole('status', { name: '选择摘要' })).toHaveTextContent('全图'))
  })

  it('聚类与 marker 执行状态、复核状态分两行，历史失效不冒充当前', async () => {
    state.umap = umap
    state.markers = markers
    state.candidateClusters = []
    plot.handlers = []
    renderExplorer()

    fireEvent.click(await screen.findByRole('button', { name: /簇 0/ }))

    await waitFor(() => expect(screen.getByText(/聚类执行：完成/)).toBeInTheDocument())
    await waitFor(() => expect(state.candidateClusters).toContain('0'))
    expect(screen.getByText(/聚类执行：完成/)).toHaveTextContent('历史失效（来源已变化）')
    expect(screen.getByText(/marker执行：完成/)).toHaveTextContent('拒绝（当前）')
    expect(screen.queryByText('待审')).not.toBeInTheDocument()
  })

  it('当前接受复核后才显示单簇候选，并区分组织适用性', async () => {
    state.umap = umap
    state.markers = {
      ...markers,
      attempts: [{ ...markers.attempts[0], review: { ...markers.attempts[0].review!, decision: 'accepted' } }],
    }
    state.calls = []
    state.candidateCalls = []
    plot.handlers = []
    renderExplorer()

    expect(screen.queryByText('候选细胞类型（探索性）')).not.toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: /簇 0/ }))

    expect(await screen.findByText('候选细胞类型（探索性）')).toBeInTheDocument()
    expect(screen.getByText('T cell')).toBeInTheDocument()
    expect(screen.getByText('组织匹配')).toBeInTheDocument()
    expect(screen.getByText('匹配 marker：A')).toBeInTheDocument()
    expect(screen.getByText(/E1 · 支持依据/)).toBeInTheDocument()
    expect(state.candidateCalls).toEqual(['a2'])
  })

  it('可记录暂定选择，并显示当前与历史记录', async () => {
    state.umap = umap
    state.markers = {
      ...markers,
      attempts: [{ ...markers.attempts[0], review: { ...markers.attempts[0].review!, decision: 'accepted' } }],
    }
    state.calls = []
    state.candidateCalls = []
    plot.handlers = []
    renderExplorer()

    fireEvent.click(await screen.findByRole('button', { name: /簇 0/ }))
    expect(await screen.findByText('记录判断')).toBeInTheDocument()
    expect(screen.getByText(/历史 · 暂定选择：T cell/)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('暂定标签'), { target: { value: 'T cell' } })
    fireEvent.change(screen.getByLabelText('判断理由'), { target: { value: '标志物与组织相符' } })
    fireEvent.click(screen.getByRole('button', { name: '保存记录' }))

    expect(await screen.findByText('记录已保存。')).toBeInTheDocument()
  })
})

