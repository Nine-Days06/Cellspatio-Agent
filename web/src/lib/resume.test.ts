import { afterEach, describe, expect, it, vi } from 'vitest'
import { LAST_SESSION_KEY, pickResumeSession, readLastSession, rememberSession } from '@/lib/resume'
import type { SessionSummary } from '@/lib/types'

function summary(id: string, archived = false): SessionSummary {
  return {
    id,
    title: id,
    title_source: 'derived',
    updated_at: '2026-12-01T00:00:00Z',
    message_count: 0,
    project_id: null,
    pinned: false,
    archived_at: archived ? '2026-12-01T00:00:00Z' : null,
  }
}

afterEach(() => {
  localStorage.removeItem(LAST_SESSION_KEY)
  delete window.__TAURI__
})

describe('resume', () => {
  it('只恢复仍存在且未归档的会话', () => {
    const sessions = [summary('s1'), summary('s2', true)]
    expect(pickResumeSession(sessions, 's1')?.id).toBe('s1')
    expect(pickResumeSession(sessions, 's2')).toBeNull()
    expect(pickResumeSession(sessions, 'gone')).toBeNull()
    expect(pickResumeSession(sessions, null)).toBeNull()
  })

  it('非 Tauri 宿主不写记忆', () => {
    rememberSession('s1')
    expect(readLastSession()).toBeNull()
  })

  it('Tauri 宿主写入并可读回', () => {
    window.__TAURI__ = { core: { invoke: vi.fn() } }
    rememberSession('s1')
    expect(readLastSession()).toBe('s1')
  })
})
