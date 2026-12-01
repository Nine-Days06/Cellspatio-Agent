import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StageSpine } from '@/components/StageSpine'

describe('StageSpine', () => {
  it('只渲染后端状态并支持选择', () => {
    const onSelect = vi.fn()
    render(
      <StageSpine
        stages={[
          { id: 'qc', label: 'QC', status: 'done', updated_at: null },
          { id: 'filter', label: '过滤', status: 'review', updated_at: null },
        ]}
        loading={false}
        selected="filter"
        onSelect={onSelect}
      />,
    )

    expect(screen.getByRole('navigation', { name: '分析阶段' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /过滤/ })).toHaveAttribute('aria-current', 'step')
    fireEvent.click(screen.getByRole('button', { name: /QC/ }))
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'qc' }))
  })

  it('无阶段时显示空态', () => {
    render(<StageSpine stages={[]} loading={false} selected={null} onSelect={() => undefined} />)
    expect(screen.getByText('还没有可显示的分析阶段。')).toBeInTheDocument()
  })
})
