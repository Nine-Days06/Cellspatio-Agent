import { act, render as renderBase, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from '@/App'
import { LAST_SESSION_KEY } from '@/lib/resume'

const listSessionsMock = vi.fn()
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, listSessions: (...args: unknown[]) => listSessionsMock(...args) }
})
vi.mock('@/pages/ChatPage', () => ({ ChatPage: () => <div>chat-page</div> }))
vi.mock('@/pages/KnowledgePage', () => ({ KnowledgePage: () => <div>knowledge-page</div> }))
vi.mock('@/pages/RunsPage', () => ({ RunsPage: () => <div>runs-page</div> }))

function render(ui: ReactElement) {
  return renderBase(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {ui}
    </QueryClientProvider>,
  )
}

afterEach(() => {
  window.history.pushState({}, '', '/')
  localStorage.removeItem(LAST_SESSION_KEY)
  delete window.__TAURI__
  listSessionsMock.mockReset()
})

describe('App 页面容器', () => {
  it('首页在常驻外壳内，landmark 结构单一', () => {
    window.history.pushState({}, '', '/')
    render(<App />)

    const shell = document.querySelector('[data-testid="app-shell"]')
    expect(shell).not.toBeNull()
    expect(shell).toContainElement(screen.getByRole('heading', { name: '继续你的分析' }))
    expect(screen.getAllByRole('banner')).toHaveLength(1)
    expect(screen.getAllByRole('navigation')).toHaveLength(1)
    expect(screen.getAllByRole('main')).toHaveLength(1)
    expect(screen.getAllByRole('contentinfo')).toHaveLength(1)
  })

  it('登录页不在外壳内，标题保持可访问名称', () => {
    window.history.pushState({}, '', '/login')
    render(<App />)

    expect(screen.getByRole('heading', { name: '登录管理账户' })).toBeInTheDocument()
    expect(document.querySelector('[data-testid="app-shell"]')).toBeNull()
  })

  it('主路由共用常驻外壳，切换时外壳不重建', () => {
    window.history.pushState({}, '', '/workspace')
    const { container } = render(<App />)

    const shell = container.querySelector('[data-testid="app-shell"]')
    expect(shell).not.toBeNull()
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)
    expect(screen.getByRole('button', { name: '工作台' })).toHaveAttribute('aria-current', 'page')

    act(() => {
      window.history.pushState({}, '', '/settings')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    expect(container.querySelector('[data-testid="app-shell"]')).toBe(shell)
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)
    expect(screen.getByRole('button', { name: '设置' })).toHaveAttribute('aria-current', 'page')

    act(() => {
      window.history.pushState({}, '', '/knowledge')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    expect(container.querySelector('[data-testid="app-shell"]')).toBe(shell)
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)
    expect(screen.getByRole('button', { name: '知识库' })).toHaveAttribute('aria-current', 'page')
  })

  it('项目运行页在常驻外壳内，导航高亮运行', () => {
    window.history.pushState({}, '', '/runs')
    render(<App />)

    expect(screen.getByText('runs-page')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '运行' })).toHaveAttribute('aria-current', 'page')
  })

  it('桌面启动恢复到仍存在的上次会话', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(null) } }
    localStorage.setItem(LAST_SESSION_KEY, 's1')
    listSessionsMock.mockResolvedValue({
      sessions: [{
        id: 's1',
        title: '上次会话',
        title_source: 'explicit',
        updated_at: '2026-12-01T00:00:00Z',
        message_count: 1,
        project_id: null,
        pinned: false,
        archived_at: null,
      }],
    })
    window.history.pushState({}, '', '/')
    render(<App />)
    await waitFor(() => expect(window.location.pathname).toBe('/workspace'))
    expect(screen.getByText('chat-page')).toBeInTheDocument()
  })

  it('桌面端根路径直接进入工作台，不渲染主页', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(null) } }
    window.history.pushState({}, '', '/')
    render(<App />)

    await waitFor(() => expect(screen.getByText('chat-page')).toBeInTheDocument())
    expect(screen.queryByText(/继续你的分析/)).toBeNull()
  })
})
