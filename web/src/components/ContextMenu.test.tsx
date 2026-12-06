import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { ContextMenu } from '@/components/ContextMenu'

describe('ContextMenu', () => {
  it('渲染菜单项与禁用/危险态', () => {
    render(
      <ContextMenu
        open
        x={10}
        y={20}
        ariaLabel="测试菜单"
        items={[
          { id: 'rename', label: '重命名', onSelect: vi.fn() },
          { id: 'copy', label: '复制', disabled: true, onSelect: vi.fn() },
          { id: 'delete', label: '删除', danger: true, onSelect: vi.fn() },
        ]}
        onClose={vi.fn()}
      />,
    )
    expect(screen.getByRole('menu', { name: '测试菜单' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: '复制' })).toBeDisabled()
    expect(screen.getByRole('menuitem', { name: '删除' })).toHaveAttribute('data-danger', 'true')
  })

  it('点击菜单项先执行动作再关闭', () => {
    const onSelect = vi.fn()
    const onClose = vi.fn()
    render(
      <ContextMenu
        open
        x={0}
        y={0}
        items={[{ id: 'rename', label: '重命名', onSelect }]}
        onClose={onClose}
      />,
    )
    fireEvent.click(screen.getByRole('menuitem', { name: '重命名' }))
    expect(onSelect).toHaveBeenCalledTimes(1)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('Esc 关闭菜单', () => {
    const onClose = vi.fn()
    render(
      <ContextMenu
        open
        x={0}
        y={0}
        items={[{ id: 'rename', label: '重命名', onSelect: vi.fn() }]}
        onClose={onClose}
      />,
    )
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })

  it('方向键在菜单项间移动焦点', () => {
    render(
      <ContextMenu
        open
        x={0}
        y={0}
        items={[
          { id: 'a', label: '第一项', onSelect: vi.fn() },
          { id: 'b', label: '第二项', onSelect: vi.fn() },
        ]}
        onClose={vi.fn()}
      />,
    )
    const first = screen.getByRole('menuitem', { name: '第一项' })
    const second = screen.getByRole('menuitem', { name: '第二项' })
    expect(first).toHaveFocus()
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'ArrowDown' })
    expect(second).toHaveFocus()
  })

  it('关闭时不渲染', () => {
    render(
      <ContextMenu open={false} x={0} y={0} items={[]} onClose={vi.fn()} />,
    )
    expect(screen.queryByRole('menu')).toBeNull()
  })
})
