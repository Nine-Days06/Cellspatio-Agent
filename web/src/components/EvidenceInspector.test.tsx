import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { EvidenceInspector } from '@/components/EvidenceInspector'

const entries = [
  {
    messageId: 1,
    evidence_id: 'E1',
    source_id: 'S1',
    title: 'Paper A',
    content: 'first snippet',
    locator: 'p.1',
  },
  {
    messageId: 2,
    evidence_id: 'E2',
    source_id: 'S1',
    title: 'Paper A',
    content: 'second snippet',
    locator: 'p.2',
  },
]

describe('EvidenceInspector', () => {
  it('按来源聚合、共享选中并支持固定', () => {
    const onSelect = vi.fn()
    const onTogglePin = vi.fn()
    render(
      <EvidenceInspector
        entries={entries}
        sources={[{ source_id: 'S1', title: 'Paper A', year: '2024', evidence_ids: ['E1', 'E2'] }]}
        selected={{ messageId: 2, evidenceId: 'E2' }}
        onSelect={onSelect}
        pinned={false}
        onTogglePin={onTogglePin}
        open
        onClose={() => undefined}
      />,
    )

    expect(screen.getByText('来源 1')).toBeInTheDocument()
    expect(screen.getByText('片段 2')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /first snippet/ }))
    expect(onSelect).toHaveBeenCalledWith({ messageId: 1, evidenceId: 'E1' })
    fireEvent.click(screen.getByRole('button', { name: '固定' }))
    expect(onTogglePin).toHaveBeenCalled()
  })

  it('没有证据时不渲染面板', () => {
    const { container } = render(
      <EvidenceInspector
        entries={[]}
        sources={[]}
        selected={null}
        onSelect={() => undefined}
        pinned={false}
        onTogglePin={() => undefined}
        open
        onClose={() => undefined}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
