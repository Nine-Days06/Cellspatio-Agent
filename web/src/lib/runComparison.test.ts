import { describe, expect, it } from 'vitest'

import { compareInputIdentity, comparisonGroups } from '@/lib/runComparison'
import type { ProjectRunDetail, RunInputSummary } from '@/lib/types'

function input(files: RunInputSummary['files']): RunInputSummary {
  return { name: 'counts.mtx', cells: 100, features: 50, zero_count_cells: 0, warnings: [], files }
}

function detail(overrides: {
  filter?: { version: string | null; params?: Record<string, unknown>; result?: Record<string, unknown> }
  pca?: { version: string | null; result?: Record<string, unknown> }
  cluster?: { version: string | null; params?: Record<string, unknown>; result?: Record<string, unknown> }
  dims?: number[]
} = {}): ProjectRunDetail {
  const stage = (id: string, version: string | null, params: Record<string, unknown> | null, result: Record<string, unknown> | null) => ({
    id,
    label: id,
    status: 'done' as const,
    updated_at: null,
    execution_status: 'completed',
    review: null,
    attempts: [
      {
        attempt_id: `${id}-1`,
        status: 'completed',
        created_at: '2026-01-01T00:00:00',
        finished_at: null,
        tool_version: version,
        parameters: params,
        missing: [],
        result,
        review: null,
      },
    ],
    reviews: [],
    artifacts: [],
  })
  return {
    project: { id: 'p', label: 'P', archived_at: null },
    session: { id: 's', title: 'S', archived_at: null },
    run: { project_id: 'p', session_id: 's', session_title: 'S', session_archived_at: null, run_id: 'r', revision: 1, last_activity_at: null, input: input([]), stages: [] },
    stages: [
      stage(
        'filter',
        overrides.filter?.version === undefined ? 'v1' : overrides.filter.version,
        overrides.filter?.params ?? { n_feature_min: 200, n_feature_max: 2500, percent_mt_max: 20 },
        overrides.filter?.result ?? { cells: 100, features: 50 },
      ),
      stage(
        'pca',
        overrides.pca?.version === undefined ? 'v1' : overrides.pca.version,
        null,
        overrides.pca?.result ?? { actual_pcs: 30 },
      ),
      {
        ...stage('dimensions', 'v1', null, { dims: overrides.dims ?? [1, 2, 3] }),
        reviews: [
          { review_id: 'rv', dims: overrides.dims ?? [1, 2, 3], reason: null, created_at: null, current: true, invalidated_reason: null },
        ],
      },
      stage(
        'cluster',
        overrides.cluster?.version === undefined ? 'v1' : overrides.cluster.version,
        overrides.cluster?.params ?? { dims: [1, 2, 3], protocol: { minimum_cells: 31 } },
        overrides.cluster?.result ?? {
          cells: 100,
          clusters: 7,
          cluster_sizes: [
            { cluster_id: '0', cells: 60 },
            { cluster_id: '1', cells: 40 },
          ],
        },
      ),
    ],
    checklist: [],
    blocked: [],
    readonly: true,
  }
}

describe('compareInputIdentity', () => {
  it('treats same bytes and sha256 under different names as the same input', () => {
    const left = input([{ name: 'a.mtx', bytes: 10, sha256: 'abc' }])
    const right = input([{ name: 'b.mtx', bytes: 10, sha256: 'abc' }])

    expect(compareInputIdentity(left, right).status).toBe('same')
  })

  it('reports different content instead of silently comparing', () => {
    const left = input([{ name: 'a.mtx', bytes: 10, sha256: 'abc' }])
    const right = input([{ name: 'a.mtx', bytes: 10, sha256: 'def' }])
    const verdict = compareInputIdentity(left, right)

    expect(verdict.status).toBe('different')
    expect(verdict.reason).toContain('a.mtx')
  })

  it('is unknown when a file has no recorded sha256', () => {
    const left = input([{ name: 'a.mtx', bytes: 10, sha256: null }])
    const right = input([{ name: 'a.mtx', bytes: 10, sha256: 'abc' }])

    expect(compareInputIdentity(left, right).status).toBe('unknown')
  })

  it('is unknown when no files are recorded', () => {
    expect(compareInputIdentity(input([]), input([])).status).toBe('unknown')
  })
})

describe('comparisonGroups', () => {
  it('marks rows comparable when both sides share a tool version', () => {
    const groups = comparisonGroups(detail(), detail())

    expect(groups.map((group) => group.id)).toEqual(['filter', 'pca', 'cluster'])
    expect(groups[0].rows.every((row) => row.state === 'comparable')).toBe(true)
  })

  it('keeps both facts but marks them incomparable when tool versions differ', () => {
    const groups = comparisonGroups(detail(), detail({ filter: { version: 'v2' } }))

    expect(groups[0].rows[0]).toMatchObject({ left: '100', right: '100', state: 'incomparable' })
    expect(groups[0].definitionNote).toContain('工具版本不同')
  })

  it('marks rows incomparable when a tool version is missing', () => {
    const groups = comparisonGroups(detail(), detail({ cluster: { version: null } }))

    expect(groups[2].rows[0].state).toBe('unknown')
  })

  it('marks rows incomparable when the recorded protocol differs', () => {
    const groups = comparisonGroups(
      detail(),
      detail({ cluster: { version: 'v1', params: { dims: [1, 2, 3], protocol: { minimum_cells: 10 } } } }),
    )

    expect(groups[2].rows[0].state).toBe('incomparable')
    expect(groups[2].definitionNote).toContain('minimum_cells')
  })

  it('marks a missing value as missing instead of zero', () => {
    const groups = comparisonGroups(detail(), detail({ pca: { version: 'v1', result: {} } }))
    const row = groups[1].rows.find((item) => item.label === '可用 PC')

    expect(row).toMatchObject({ left: '30', right: null, state: 'missing' })
  })

  it('reads the latest dimension review and cluster protocol facts', () => {
    const groups = comparisonGroups(detail({ dims: [1, 2, 3] }), detail({ dims: [1, 2] }))
    const cluster = groups[2].rows

    expect(groups[1].rows.find((row) => row.label === '选择维度')?.right).toBe('1, 2')
    expect(cluster.find((row) => row.label === '使用维度')?.left).toBe('1, 2, 3')
    expect(cluster.find((row) => row.label === '最小细胞数')?.left).toBe('31')
    expect(cluster.find((row) => row.label === '簇大小')?.left).toBe('0: 60；1: 40')
    expect(groups[2].leftAttempt).toBe('cluster-1')
  })

  it('prefers the current dimension review over a newer invalidated one', () => {
    const right = detail({ dims: [1, 2, 3] })
    right.stages = right.stages.map((current) =>
      current.id === 'dimensions'
        ? {
            ...current,
            reviews: [
              { review_id: 'old', dims: [1, 2, 3], reason: null, created_at: null, current: false, invalidated_reason: '已失效' },
              { review_id: 'new', dims: [1, 2], reason: null, created_at: null, current: true, invalidated_reason: null },
            ],
          }
        : current,
    )
    const groups = comparisonGroups(detail({ dims: [1, 2] }), right)

    expect(groups[1].rows.find((row) => row.label === '选择维度')?.right).toBe('1, 2')
  })
})
