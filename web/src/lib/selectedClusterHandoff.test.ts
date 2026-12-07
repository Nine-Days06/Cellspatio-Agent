import { beforeEach, describe, expect, it } from 'vitest'
import {
  clearClusterPreview,
  stageClusterPreview,
  takeClusterPreview,
} from '@/lib/selectedClusterHandoff'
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
  summary: '摘要',
  version: 'a'.repeat(64),
  recipient: { provider: 'openai', model: 'x', endpoint: 'b'.repeat(16), endpoint_label: 'h' },
}

beforeEach(() => clearClusterPreview())

describe('selectedClusterHandoff', () => {
  it('只被目标会话消费一次', () => {
    stageClusterPreview('s1', preview, 'local')
    expect(takeClusterPreview('other')).toBeNull()
    expect(takeClusterPreview('s1')).toMatchObject({ preview, retrievalBackend: 'local' })
    expect(takeClusterPreview('s1')).toBeNull()
  })

  it('切换来源会覆盖旧预览', () => {
    stageClusterPreview('s1', preview, 'local')
    stageClusterPreview('s2', { ...preview, identity: { ...preview.identity, session_id: 's2' } }, 'remote')
    expect(takeClusterPreview('s1')).toBeNull()
    expect(takeClusterPreview('s2')).toMatchObject({ retrievalBackend: 'remote' })
  })
})
