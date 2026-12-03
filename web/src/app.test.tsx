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
  it('首页在动效容器内，标题保持可访问名称', () => {
    window.history.pushState({}, '', '/')
    render(<App />)

    expect(
      screen.getByRole('heading', { name: '继续你的分析' }),
    ).toBeInTheDocument()
    expect(document.querySelector('.motion-page')).toContainElement(
      screen.getByRole('heading', { name: '继续你的分析' }),
    )
  })

  it('登录页在动效容器内，标题保持可访问名称', () => {
    window.history.pushState({}, '', '/login')
    render(<App />)

    expect(screen.getByRole('heading', { name: '登录管理账户' })).toBeInTheDocument()
    expect(document.querySelector('.motion-page')).toContainElement(
      screen.getByRole('heading', { name: '登录管理账户' }),
    )
  })

  it('主路由共用常驻外壳，切换时外壳不重建', () => {
    window.history.pushState({}, '', '/workspace')
    const { container } = render(<App />)

    const shell = container.querySelector('[data-testid="app-shell"]')
    expect(shell).not.toBeNull()
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)

    act(() => {
      window.history.pushState({}, '', '/settings')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    expect(container.querySelector('[data-testid="app-shell"]')).toBe(shell)
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)

    act(() => {
      window.history.pushState({}, '', '/knowledge')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    expect(container.querySelector('[data-testid="app-shell"]')).toBe(shell)
    expect(container.querySelectorAll('[data-testid="app-titlebar"]')).toHaveLength(1)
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
})
