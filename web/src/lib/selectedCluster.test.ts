import { describe, expect, it } from 'vitest'
import {
  clusterSelectionFromPreview,
  isSelectedClusterBinding,
  retrievalScopeLabel,
  runSearchFromBinding,
} from '@/lib/selectedCluster'
import type { ClusterPreview } from '@/lib/types'

const preview: ClusterPreview = {
  identity: {
    project_id: 'p1',
    session_id: 's1',
    run_id: 'r1',
    cluster_attempt_id: 'a1',
    marker_attempt_id: 'm1',
    cluster_id: '0',
    review_id: '0123456789abcdef0123456789abcdef',
  },
  summary: '实际发送文本',
  version: 'a'.repeat(64),
  recipient: {
    provider: 'openai',
    model: 'gpt-x',
    endpoint: 'b'.repeat(16),
    endpoint_label: 'api.example.com:8443',
  },
}

describe('selectedCluster helpers', () => {
  it('预览转换为发送选择时保留身份、版本与接收方', () => {
    expect(clusterSelectionFromPreview(preview)).toEqual({
      ...preview.identity,
      version: preview.version,
      recipient: preview.recipient,
    })
  })

  it('历史绑定校验拒绝缺字段或空版本', () => {
    expect(isSelectedClusterBinding({ ...preview.identity, version: preview.version })).toBe(true)
    expect(isSelectedClusterBinding({ ...preview.identity, version: '' })).toBe(false)
    expect(isSelectedClusterBinding({ ...preview.identity, run_id: undefined })).toBe(false)
    expect(isSelectedClusterBinding(null)).toBe(false)
  })

  it('回链查询精确定位 run、聚类尝试、marker 尝试与簇', () => {
    expect(runSearchFromBinding({ ...preview.identity, version: preview.version })).toBe(
      'project=p1&session=s1&run=r1&cluster_attempt=a1&marker_attempt=m1&cluster_id=0',
    )
  })

  it('检索范围文案明确本机与不可用状态', () => {
    expect(retrievalScopeLabel('local')).toContain('只检索本机')
    expect(retrievalScopeLabel('remote')).toContain('本轮检索不可用')
    expect(retrievalScopeLabel(undefined)).toContain('状态未知')
  })
})
