import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  SelectedClusterAttachment,
  SelectedClusterPreview,
} from '@/components/SelectedClusterPreview'
import type { ClusterPreview } from '@/lib/types'

const preview: ClusterPreview = {
  identity: {
    project_id: 'p1',
    session_id: 's1',
    run_id: 'run-123456789',
    cluster_attempt_id: 'cluster-attempt-1234',
    marker_attempt_id: 'marker-attempt-5678',
    cluster_id: '0',
    review_id: '0123456789abcdef0123456789abcdef',
  },
  summary: '以下是单细胞簇资料\n- 聚类簇：0',
  version: 'a'.repeat(64),
  recipient: {
    provider: 'openai',
    model: 'gpt-x',
    endpoint: 'b'.repeat(16),
    endpoint_label: 'api.example.com:8443',
  },
}

describe('SelectedClusterPreview', () => {
  it('完整显示实际摘要、来源、接收方和本机检索范围', () => {
    render(
      <SelectedClusterPreview
        preview={preview}
        retrievalBackend="local"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    )

    expect(screen.getByText(/以下是单细胞簇资料/)).toBeInTheDocument()
    expect(screen.getByText('run-123456789')).toBeInTheDocument()
    expect(screen.getByText('cluster-attempt-1234')).toBeInTheDocument()
    expect(screen.getByText('marker-attempt-5678')).toBeInTheDocument()
    expect(screen.getByText(/openai \/ gpt-x · api\.example\.com:8443/)).toBeInTheDocument()
    expect(screen.getByText(/只检索本机资料库/)).toBeInTheDocument()
  })

  it('远程检索设置下明确本轮不可用', () => {
    render(
      <SelectedClusterPreview
        preview={preview}
        retrievalBackend="remote"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    )
    expect(screen.getByText(/本轮检索不可用/)).toHaveTextContent('不会向远程发送查询')
  })

  it('确认与取消是两个明确动作', () => {
    const confirm = vi.fn()
    const cancel = vi.fn()
    render(
      <SelectedClusterPreview
        preview={preview}
        retrievalBackend="local"
        onConfirm={confirm}
        onCancel={cancel}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: '进入原会话讨论' }))
    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(cancel).toHaveBeenCalledTimes(1)
  })
})

describe('SelectedClusterAttachment', () => {
  it('显示已装入资料并可移除', () => {
    const remove = vi.fn()
    render(
      <SelectedClusterAttachment preview={preview} retrievalBackend="local" onRemove={remove} />,
    )
    expect(screen.getByText(/已装入所选簇资料/)).toBeInTheDocument()
    expect(screen.getByText(/查看本轮将发送的摘要/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '移除所选簇资料' }))
    expect(remove).toHaveBeenCalledTimes(1)
  })
})
