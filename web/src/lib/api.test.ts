import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  confirmAction,
  createSession,
  deleteSession,
  fetchMessages,
  fetchSidebar,
  listSessions,
  logout,
  previewSelectedCluster,
} from '@/lib/api'
import { readPendingTurn, writePendingTurn } from '@/lib/turnResume'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

let lastRequest: { url: string; init: RequestInit | undefined } | null = null

function mockFetch(handler: (url: string, init?: RequestInit) => Response) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    lastRequest = { url: String(input), init }
    return handler(String(input), init)
  })
}

beforeEach(() => {
  lastRequest = null
  vi.restoreAllMocks()
  sessionStorage.clear()
})

describe('请求形状', () => {
  it('listSessions → GET /api/sessions', async () => {
    mockFetch(() => jsonResponse(200, { sessions: [] }))
    await expect(listSessions()).resolves.toEqual({ sessions: [] })
    expect(lastRequest?.url).toBe('/api/sessions')
    expect(lastRequest?.init?.method).toBe('GET')
  })

  it('createSession 带 title 时 POST body 为 {title}', async () => {
    mockFetch(() => jsonResponse(200, { session: { id: 's1' } }))
    await createSession('肝癌项目')
    expect(lastRequest?.url).toBe('/api/sessions')
    expect(JSON.parse(String(lastRequest?.init?.body))).toEqual({ title: '肝癌项目' })
  })

  it('logout 成功后清空挂起回合，失败时保留', async () => {
    writePendingTurn('s1', { turnId: 't1', cursor: 4 })
    mockFetch(() => jsonResponse(200, { ok: true }))
    await expect(logout()).resolves.toEqual({ ok: true })
    expect(readPendingTurn('s1')).toBeNull()

    writePendingTurn('s2', { turnId: 't2', cursor: 2 })
    mockFetch(() => jsonResponse(500, { detail: '服务不可用' }))
    await expect(logout()).rejects.toThrow('服务不可用')
    expect(readPendingTurn('s2')).toEqual({ turnId: 't2', cursor: 2 })
  })

  it('fetchMessages 按显式 restore 参数组装请求', async () => {
    mockFetch(() =>
      jsonResponse(200, {
        session: { id: 's-restore' },
        messages: [],
        pending_script: null,
        soft_warn: false,
      }),
    )
    const body = await fetchMessages('s-restore', true)
    expect(lastRequest?.url).toBe('/api/sessions/s-restore/messages?restore=1')
    expect(body.soft_warn).toBe(false)
  })

  it('fetchSidebar 支持可选 session_id', async () => {
    mockFetch(() =>
      jsonResponse(200, {
        kb_stats: { initialized: true },
        env: { rscript: null, kb_path: './knowledge_base', kb_ok: true, ollama: { state: 'ready', managed: false, detail: '' } },
        soft_warn: false,
      }),
    )
    await fetchSidebar('s1')
    expect(lastRequest?.url).toBe('/api/sidebar?session_id=s1')
  })

  it('confirmAction 按 action 组装 body（script_confirm 不带 source/asset_id）', async () => {
    mockFetch(() => jsonResponse(200, { message: { id: 1 } }))
    await confirmAction({ session_id: 's1', action: 'script_confirm' })
    expect(lastRequest?.url).toBe('/api/confirm')
    expect(JSON.parse(String(lastRequest?.init?.body))).toEqual({
      session_id: 's1',
      action: 'script_confirm',
    })
  })

  it('confirmAction 的 data_confirm 带 source/asset_id/query', async () => {
    mockFetch(() => jsonResponse(200, { message: { id: 1 } }))
    await confirmAction({
      session_id: 's1',
      action: 'data_confirm',
      source: 'geo',
      asset_id: 'GSE1',
      query: '肝癌',
    })
    expect(JSON.parse(String(lastRequest?.init?.body))).toEqual({
      session_id: 's1',
      action: 'data_confirm',
      source: 'geo',
      asset_id: 'GSE1',
      query: '肝癌',
    })
  })

  it('previewSelectedCluster → GET summary 且带 marker 尝试与簇参数', async () => {
    mockFetch(() => jsonResponse(200, { identity: {}, summary: 'x', version: 'v', recipient: {} }))
    await previewSelectedCluster('p1', 's1', 'r1', 'a1', 'm1', '0')
    expect(lastRequest?.url).toBe(
      '/api/projects/p1/runs/s1/r1/clusters/a1/summary?marker_attempt_id=m1&cluster_id=0',
    )
    expect(lastRequest?.init).toBeUndefined()
  })
})

describe('错误处理', () => {
  it('409 → ApiError(status=409, message=后端 detail)', async () => {
    mockFetch(() => jsonResponse(409, { detail: '该会话已有任务在进行' }))
    await expect(deleteSession('s1')).rejects.toMatchObject({
      name: 'ApiError',
      status: 409,
      message: '该会话已有任务在进行',
    })
  })

  it('404 → ApiError(status=404)', async () => {
    mockFetch(() => jsonResponse(404, { detail: '会话不存在' }))
    await expect(fetchMessages('missing')).rejects.toMatchObject({
      status: 404,
      message: '会话不存在',
    })
  })

  it('400 → ApiError(status=400)，保留后端动作错误文案', async () => {
    mockFetch(() => jsonResponse(400, { detail: '缺少 source 或 asset_id' }))
    await expect(
      confirmAction({
        session_id: 's1',
        action: 'data_confirm',
        source: 'geo',
        asset_id: 'GSE1',
      }),
    ).rejects.toMatchObject({ status: 400, message: '缺少 source 或 asset_id' })
  })

  it('500 兜底 JSON 的 detail 也能透传', async () => {
    mockFetch(() => jsonResponse(500, { detail: '意外错误' }))
    await expect(listSessions()).rejects.toMatchObject({
      status: 500,
      message: '意外错误',
    })
  })
})

describe('fetchMessages restore adapter', () => {
  it('restore 由工作区显式传入，HTTP adapter 自己不再保存跨请求标记', async () => {
    mockFetch(() =>
      jsonResponse(200, {
        session: { id: 's-adapter' },
        messages: [],
        pending_script: null,
        soft_warn: false,
      }),
    )

    await fetchMessages('s-adapter', true)
    expect(lastRequest?.url).toBe('/api/sessions/s-adapter/messages?restore=1')
    await fetchMessages('s-adapter', true)
    expect(lastRequest?.url).toBe('/api/sessions/s-adapter/messages?restore=1')
    await fetchMessages('s-adapter', false)
    expect(lastRequest?.url).toBe('/api/sessions/s-adapter/messages')
  })
})
