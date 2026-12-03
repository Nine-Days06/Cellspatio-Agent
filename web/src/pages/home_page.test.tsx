import { fireEvent, render as renderBase, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError } from '@/lib/api'
import App from '@/App'
import { HomePage } from '@/pages/HomePage'

function render(ui: ReactElement) {
  return renderBase(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {ui}
    </QueryClientProvider>,
  )
}

const fetchWorkspaceMock = vi.fn()
const startNewWorkspaceMock = vi.fn()
const listSessionsMock = vi.fn()
const listProjectsMock = vi.fn()
const logoutMock = vi.fn()

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    fetchWorkspace: (...args: unknown[]) => fetchWorkspaceMock(...args),
    startNewWorkspace: (...args: unknown[]) => startNewWorkspaceMock(...args),
    listSessions: (...args: unknown[]) => listSessionsMock(...args),
    listProjects: (...args: unknown[]) => listProjectsMock(...args),
    logout: (...args: unknown[]) => logoutMock(...args),
  }
})

function workspace(overrides: Record<string, unknown> = {}) {
  return {
    workspace: {
      id: 'ws-1',
      kind: 'ephemeral',
      label: '临时体验空间',
      created_at: '2026-11-23T00:00:00Z',
      expires_at: '2026-11-24T00:00:00Z',
      remaining_seconds: 3600,
      expired: false,
      ...overrides,
    },
  }
}

beforeEach(() => {
  window.history.replaceState({}, '', '/')
  fetchWorkspaceMock.mockReset()
  startNewWorkspaceMock.mockReset()
  listSessionsMock.mockReset().mockResolvedValue({ sessions: [] })
  listProjectsMock.mockReset().mockResolvedValue({ projects: [] })
  logoutMock.mockReset().mockResolvedValue({ ok: true })
})

afterEach(() => {
  delete window.__TAURI__
  window.history.replaceState({}, '', '/')
})

describe('HomePage', () => {
  it('renders the project introduction and three entries', () => {
    render(<HomePage />)
    expect(screen.getByText(/继续你的分析/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '登录' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '试用' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /工作区/ })).toBeInTheDocument()
  })

  it('opens the login page', () => {
    render(<HomePage />)
    fireEvent.click(screen.getByRole('button', { name: '登录' }))
    expect(window.location.pathname).toBe('/login')
  })

  it('creates a fresh trial workspace and enters it', async () => {
    fetchWorkspaceMock.mockResolvedValue(workspace())
    startNewWorkspaceMock.mockResolvedValue(workspace({ id: 'ws-2' }))
    render(<HomePage />)

    fireEvent.click(screen.getByRole('button', { name: '试用' }))

    await waitFor(() => expect(window.location.pathname).toBe('/workspace'))
    expect(startNewWorkspaceMock).toHaveBeenCalled()
  })

  it('asks before discarding temporary data', async () => {
    fetchWorkspaceMock.mockResolvedValue(workspace())
    listSessionsMock.mockResolvedValue({
      sessions: [{ id: 's1', title: '已有会话', updated_at: '', message_count: 1, project_id: null, pinned: false, archived_at: null }],
    })
    startNewWorkspaceMock.mockResolvedValue(workspace({ id: 'ws-2' }))
    render(<HomePage />)

    fireEvent.click(screen.getByRole('button', { name: '试用' }))

    expect(await screen.findByText('放弃当前临时数据？')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '放弃并新建' }))
    await waitFor(() => expect(window.location.pathname).toBe('/workspace'))
  })

  it('enters the current workspace when one exists', async () => {
    fetchWorkspaceMock.mockResolvedValue(workspace({ kind: 'persistent', id: 'admin-ws' }))
    render(<HomePage />)

    fireEvent.click(screen.getByRole('button', { name: /工作区/ }))

    await waitFor(() => expect(window.location.pathname).toBe('/workspace'))
    expect(startNewWorkspaceMock).not.toHaveBeenCalled()
  })

  it('creates a trial workspace when none is available', async () => {
    fetchWorkspaceMock.mockRejectedValue(new ApiError(410, '已到期'))
    startNewWorkspaceMock.mockResolvedValue(workspace({ id: 'ws-2' }))
    render(<HomePage />)

    fireEvent.click(screen.getByRole('button', { name: /工作区/ }))

    await waitFor(() => expect(window.location.pathname).toBe('/workspace'))
    expect(startNewWorkspaceMock).toHaveBeenCalled()
  })

  it('桌面模式从设置按钮进入设置页', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(undefined) } }
    render(<HomePage />)

    fireEvent.click(await screen.findByRole('button', { name: '设置' }))
    expect(window.location.pathname).toBe('/settings')
  })

  it('列出最近项目与最近会话并可直接进入', async () => {
    listProjectsMock.mockResolvedValue({
      projects: [
        {
          id: 'p1',
          label: 'PBMC3k',
          kind: 'local',
          root_path: null,
          created_at: '',
          updated_at: '',
          archived_at: null,
          session_count: 1,
        },
      ],
    })
    listSessionsMock.mockResolvedValue({
      sessions: [
        { id: 's1', title: '质控与聚类', updated_at: '', message_count: 3, project_id: 'p1', pinned: false, archived_at: null },
      ],
    })
    render(<HomePage />)

    fireEvent.click(await screen.findByRole('button', { name: 'PBMC3k' }))
    expect(window.location.pathname).toBe('/workspace')
    expect(window.location.search).toContain('project=p1')

    window.history.replaceState({}, '', '/')
    fireEvent.click(screen.getByRole('button', { name: '质控与聚类' }))
    expect(window.location.search).toContain('session=s1')
  })

  it('桌面模式隐藏登录/试用/工作区，显示开始使用与本地知识库', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(undefined) } }
    render(<HomePage />)

    expect(await screen.findByRole('button', { name: '开始使用' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '本地知识库' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '登录' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '试用' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /工作区/ })).not.toBeInTheDocument()
  })

  it('每条路由只有一个 banner/nav/contentinfo', () => {
    render(<App />)
    expect(screen.getAllByRole('banner')).toHaveLength(1)
    expect(screen.getAllByRole('navigation')).toHaveLength(1)
    expect(screen.getAllByRole('main')).toHaveLength(1)
    expect(screen.getAllByRole('contentinfo')).toHaveLength(1)
  })
})
