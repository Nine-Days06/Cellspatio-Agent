import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { Splitter } from '@/components/Splitter'

describe('Splitter', () => {
  it('暴露可聚焦的竖直分隔条', () => {
    render(<Splitter ariaLabel="调整宽度" onResize={() => undefined} />)
    const separator = screen.getByRole('separator', { name: '调整宽度' })
    expect(separator).toHaveAttribute('aria-orientation', 'vertical')
    expect(separator).toHaveAttribute('tabindex', '0')
  })

  it('方向键按步长回调增量', () => {
    const onResize = vi.fn()
    render(<Splitter ariaLabel="调整宽度" onResize={onResize} step={20} />)
    const separator = screen.getByRole('separator', { name: '调整宽度' })
    fireEvent.keyDown(separator, { key: 'ArrowRight' })
    fireEvent.keyDown(separator, { key: 'ArrowLeft' })
    expect(onResize).toHaveBeenNthCalledWith(1, 20)
    expect(onResize).toHaveBeenNthCalledWith(2, -20)
  })
})
