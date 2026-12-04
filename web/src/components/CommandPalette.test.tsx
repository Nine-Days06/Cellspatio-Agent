import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CommandPalette } from '@/components/CommandPalette'

const listSessionsMock = vi.fn()
const listProjectsMock = vi.fn()
const createSessionMock = vi.fn()
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    listSessions: (...args: unknown[]) => listSessionsMock(...args),
    listProjects: (...args: unknown[]) => listProjectsMock(...args),
    createSession: (...args: unknown[]) => createSessionMock(...args),
  }
})

afterEach(() => {
  window.history.pushState({}, '', '/')
  listSessionsMock.mockReset()
  listProjectsMock.mockReset()
  createSessionMock.mockReset()
})

function openPalette(): HTMLElement {
  render(<CommandPalette />)
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
  return screen.getByRole('combobox')
}

describe('CommandPalette', () => {
  it('即时呈现，不带入场动画类', () => {
    listSessionsMock.mockResolvedValue({ sessions: [] })
    listProjectsMock.mockResolvedValue({ projects: [] })
    openPalette()
    const dialog = screen.getByRole('dialog')
    expect(dialog.className).toContain('dialog-instant')
    expect(dialog.className).not.toContain('animate-in')
    const overlay = document.querySelector('[data-slot="dialog-overlay"]')
    expect(overlay?.className).not.toContain('transition-opacity')
  })

  it('Ctrl+K 打开并跳转页面', async () => {
    listSessionsMock.mockResolvedValue({ sessions: [] })
    listProjectsMock.mockResolvedValue({ projects: [] })
    const input = openPalette()
    fireEvent.change(input, { target: { value: '知识库' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(window.location.pathname).toBe('/knowledge')
  })

  it('选择会话时发出打开事件', async () => {
    listSessionsMock.mockResolvedValue({
      sessions: [{
        id: 's1',
        title: '单细胞 QC',
        title_source: 'explicit',
        updated_at: '2026-12-01T00:00:00Z',
        message_count: 1,
        project_id: null,
        pinned: false,
        archived_at: null,
      }],
    })
    listProjectsMock.mockResolvedValue({ projects: [] })
    const opened = vi.fn()
    window.addEventListener('cellspatio:open-session', opened)
    const input = openPalette()
    await waitFor(() => expect(screen.getByRole('option', { name: /单细胞 QC/ })).toBeInTheDocument())
    fireEvent.change(input, { target: { value: 'QC' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(opened).toHaveBeenCalledTimes(1)
    window.removeEventListener('cellspatio:open-session', opened)
  })
})
