import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppRail, AppTitleBar } from '@/components/AppChrome'

afterEach(() => {
  delete window.__TAURI__
})

describe('AppTitleBar 窗口控制', () => {
  it('桌面端显示窗口按钮并调用 Rust 命令', () => {
    const invoke = vi.fn().mockResolvedValue(undefined)
    window.__TAURI__ = { core: { invoke } }
    render(<AppTitleBar />)

    fireEvent.click(screen.getByRole('button', { name: '最小化' }))
    expect(invoke).toHaveBeenCalledWith('window_minimize', undefined)
    expect(screen.getByRole('button', { name: '最大化' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '关闭' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '返回工作台' })).toBeInTheDocument()
  })

  it('hosted 不渲染窗口按钮', () => {
    render(<AppTitleBar />)
    expect(screen.queryByRole('button', { name: '最小化' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '返回主页' })).toBeInTheDocument()
  })

  it('工作台栏的项目按钮切换面板，而不是只尝试打开移动抽屉', () => {
    const dispatch = vi.spyOn(window, 'dispatchEvent')
    render(<AppRail active="workspace" />)

    fireEvent.click(screen.getByRole('button', { name: '项目与会话' }))

    expect(dispatch).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'cellspatio:toggle-panel', detail: 'projects' }),
    )
    dispatch.mockRestore()
  })
})
