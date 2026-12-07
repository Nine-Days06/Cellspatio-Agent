/** ChatPage 接线测试（T8）。
 *
 * Mock 架构（契约优先，与计划草图的过期写法不同）：
 * - `@/lib/api` 部分 mock：保留真实 `fetchMessages` 与 `ApiError`；?restore=1 的
 *   「每会话首次成功才消费」状态在 SessionWorkspace，ChatPage 只需触发 useMessages；
 * - `@/lib/sse` 部分 mock：只拦截 `streamChat`，其余导出原样保留；
 * - queries 走真实实现 + 每用例独立 QueryClient；全局 fetch 只服务 /messages，
 *   按 sid 路由载荷，从而真实验证 restore=1 与 hydrate 链路。
 *
 * 会话 id 每用例唯一：SessionWorkspace 单例的 restore 标记跨用例存活，
 * 同一 sid 的第二次拉取不再带 restore=1。
 */
import { StrictMode } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { EMPTY_FALLBACK } from '@/components/MessageList'
import { ChatPage } from '@/pages/ChatPage'
import { ApiError } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import {
  clearClusterPreview,
  stageClusterPreview,
  takeClusterPreview,
} from '@/lib/selectedClusterHandoff'
import type {
  ClusterPreview,
  DataCardPayload,
  MessagesResponse,
  PendingScript,
  ScriptCardPayload,
  SessionSummary,
  WireMessage,
} from '@/lib/types'
import { useChatStore } from '@/store/chat'

// vi.mock 工厂会被提升到 import 之前：工厂体内只能以闭包延迟引用这些函数，
// 测试体内则直接使用。工厂执行期（import 阶段）不读取变量，无 TDZ 风险。
const listSessionsMock = vi.fn()
const listProjectsMock = vi.fn()
const fetchSidebarMock = vi.fn()
const confirmActionMock = vi.fn()
const createSessionMock = vi.fn()
const deleteSessionMock = vi.fn()
const registerLocalInputMock = vi.fn()
const streamChatMock = vi.fn()
const fetchMock = vi.fn()

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    listSessions: (...args: unknown[]) => listSessionsMock(...args),
  listProjects: (...args: unknown[]) => listProjectsMock(...args),
    fetchSidebar: (...args: unknown[]) => fetchSidebarMock(...args),
    confirmAction: (...args: unknown[]) => confirmActionMock(...args),
    createSession: (...args: unknown[]) => createSessionMock(...args),
    deleteSession: (...args: unknown[]) => deleteSessionMock(...args),
    registerLocalInput: (...args: unknown[]) => registerLocalInputMock(...args),
    fetchStages: () => Promise.resolve({ run_id: null, stages: [] }),
    fetchStatus: () =>
      Promise.resolve({
        service: 'ok',
        model: 'glm-4.6',
        model_configured: true,
        knowledge_backend: 'local',
        disk_free: 64 * 1024 ** 3,
        disk_total: 512 * 1024 ** 3,
        active_runs: 0,
        active_titles: [],
      }),
  }
})
vi.mock('@/lib/sse', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/sse')>()
  return {
    ...actual,
    streamChat: (...args: unknown[]) => streamChatMock(...args),
  }
})

/** 按 sid 存放 /messages 响应；未 seed 的 sid 返回空历史（session.id 与请求一致）。 */
const payloads = new Map<string, MessagesResponse>()

function sessionFor(sid: string): MessagesResponse['session'] {
  return {
    id: sid,
    title: '测试会话',
    title_source: 'derived',
    created_at: '2026-10-01T00:00:00Z',
    updated_at: '2026-10-01T00:00:00Z',
    summary: null,
    summary_upto: 0,
    downloaded_assets: [],
    project_id: null,
    pinned: false,
    archived_at: null,
  }
}

function seedMessages(
  sid: string,
  messages: WireMessage[],
  extra: Partial<MessagesResponse> = {},
): void {
  payloads.set(sid, {
    session: sessionFor(sid),
    messages,
    pending_script: null,
    soft_warn: false,
    ...extra,
  })
}

function routeFetch(url: unknown): Promise<unknown> {
  const match = /\/sessions\/([^/]+)\/messages/.exec(String(url))
  if (!match) {
    return Promise.resolve({ ok: false, status: 404, json: async () => ({ detail: '未找到' }) })
  }
  const sid = decodeURIComponent(match[1])
  const payload =
    payloads.get(sid) ??
    ({ session: sessionFor(sid), messages: [], pending_script: null, soft_warn: false } as MessagesResponse)
  // 每次响应返回新对象，模拟真实 JSON 解析；否则 React Query 复用同一引用会掩盖 hydrate。
  return Promise.resolve({ ok: true, status: 200, json: async () => structuredClone(payload) })
}

let sidSeq = 0
function nextSid(): string {
  sidSeq += 1
  return `t${sidSeq}`
}

let msgSeq = 0
function makeMsg(sid: string, overrides: Partial<WireMessage> = {}): WireMessage {
  msgSeq += 1
  return {
    id: msgSeq,
    session_id: sid,
    seq: msgSeq,
    role: 'assistant',
    content: '历史回答',
    timestamp: '2026-10-01T00:00:00Z',
    results: null,
    pending_script: null,
    ...overrides,
  }
}

function makeSummary(id: string, title = '测试会话'): SessionSummary {
  return {
    id,
    title,
    title_source: 'derived',
    updated_at: '2026-10-01T00:00:00Z',
    message_count: 0,
    project_id: null,
    pinned: false,
    archived_at: null,
  }
}

function clusterPreviewFor(sid: string): ClusterPreview {
  return {
    identity: {
      project_id: 'p1',
      session_id: sid,
      run_id: 'r1',
      cluster_attempt_id: 'a1',
      marker_attempt_id: 'm1',
      cluster_id: '0',
      review_id: '0123456789abcdef0123456789abcdef',
    },
    summary: '以下是单簇资料\n- 聚类簇：0',
    version: 'a'.repeat(64),
    recipient: {
      provider: 'openai',
      model: 'gpt-x',
      endpoint: 'b'.repeat(16),
      endpoint_label: 'api.example.com',
    },
  }
}

function pendingCard(overrides: Partial<ScriptCardPayload> = {}): ScriptCardPayload {
  return {
    message_id: 7,
    script: 'x <- 1',
    analysis_type: null,
    params: {},
    method_context: null,
    user_request: '跑分析',
    status: 'pending',
    ...overrides,
  }
}

interface ReadyOptions {
  messages?: WireMessage[]
  extra?: Partial<MessagesResponse>
  sessions?: SessionSummary[]
}

/** 渲染 ChatPage 并等待「自动选中首个会话 → 拉历史 → hydrate」完成。 */
async function renderReady(sid: string, options: ReadyOptions = {}): Promise<QueryClient> {
  const messages = options.messages ?? [makeMsg(sid)]
  seedMessages(sid, messages, options.extra)
  listSessionsMock.mockResolvedValue({ sessions: options.sessions ?? [makeSummary(sid)] })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <ChatPage />
    </QueryClientProvider>,
  )
  // history 深等于种子载荷 = hydrate 已落地（初始 history 为空，不会误判）
  await waitFor(() => expect(useChatStore.getState().history).toEqual(messages))
  return client
}

beforeEach(() => {
  useChatStore.setState({
    sessionId: null,
    history: [],
    draft: '',
    busy: false,
    tools: [],
    notice: null,
    charts: [],
    scriptCard: null,
    dataCard: null,
    softWarn: false,
  })
  listSessionsMock.mockReset()
  listProjectsMock.mockReset()
  fetchSidebarMock.mockReset()
  confirmActionMock.mockReset()
  createSessionMock.mockReset()
  deleteSessionMock.mockReset()
  registerLocalInputMock.mockReset()
  streamChatMock.mockReset()
  fetchMock.mockReset()
  localStorage.removeItem('cellspatio.lastSession')
  // 默认挂起流：模拟「进行中不返回」的长任务，用于约束 2/3 断言
  streamChatMock.mockImplementation(() => new Promise<void>(() => {}))
  listSessionsMock.mockResolvedValue({ sessions: [] })
  listProjectsMock.mockResolvedValue({ projects: [] })
  fetchSidebarMock.mockResolvedValue({
    kb_stats: { initialized: true },
    env: {
      rscript: 'C:/R/Rscript.exe',
      kb_path: './knowledge_base',
      kb_ok: true,
      ollama: { state: 'ready', managed: false, detail: '' },
    },
    soft_warn: false,
  })
  fetchMock.mockImplementation(routeFetch)
  payloads.clear()
  clearClusterPreview()
  vi.stubGlobal('fetch', fetchMock)
})

it('优先打开上次会话', async () => {
  const saved = nextSid()
  const other = nextSid()
  seedMessages(saved, [makeMsg(saved)])
  listSessionsMock.mockResolvedValue({ sessions: [makeSummary(other), makeSummary(saved)] })
  localStorage.setItem('cellspatio.lastSession', saved)
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ChatPage />
    </QueryClientProvider>,
  )
  await waitFor(() => expect(useChatStore.getState().sessionId).toBe(saved))
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  delete window.__TAURI__
})

describe('ChatPage 本地输入', () => {
  it('桌面模式不显示到期横幅与退出，仍提供上传入口', async () => {
    const sid = nextSid()
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(undefined) } }
    fetchSidebarMock.mockResolvedValue({
      kb_stats: { initialized: true },
      env: {
        rscript: 'C:/R/Rscript.exe',
        kb_path: './knowledge_base',
        kb_ok: true,
        ollama: { state: 'ready', managed: false, detail: '' },
      },
      soft_warn: false,
      workspace: {
        id: null,
        kind: 'local',
        label: '',
        status: 'active',
        root_path: 'D:/data',
        principal_kind: 'local',
        expired: false,
        remaining_seconds: 0,
      },
    })

    await renderReady(sid)

    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText(/临时体验空间/)).toBeNull()
    expect(screen.getByRole('button', { name: '上传数据' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /模型 glm-4\.6/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /磁盘 64\.0 GB 可用/ })).toBeInTheDocument()
  })

  it('状态栏点击展开详情，Esc 关闭', async () => {
    const sid = nextSid()
    await renderReady(sid)

    fireEvent.click(await screen.findByRole('button', { name: /运行 0/ }))
    expect(screen.getByRole('dialog', { name: '运行 0 详情' })).toBeInTheDocument()
    expect(screen.getByText('当前没有运行中的分析。')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('离线时显示横幅并说明本地分析仍可用', async () => {
    const sid = nextSid()
    Object.defineProperty(navigator, 'onLine', { value: false, configurable: true })
    await renderReady(sid)

    expect(screen.getByRole('alert')).toHaveTextContent('知识检索不可用')
    Object.defineProperty(navigator, 'onLine', { value: true, configurable: true })
    window.dispatchEvent(new Event('online'))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  })

  it('临时工作区 410 时显示新建入口，而不是空白工作台', async () => {
    const sid = nextSid()
    fetchSidebarMock.mockRejectedValue(new ApiError(410, '临时工作区已到期'))

    await renderReady(sid)

    expect(await screen.findByRole('alert')).toHaveTextContent('已到期')
    expect(screen.getByRole('alert')).toHaveClass('motion-fade')
    expect(screen.getByRole('button', { name: '新建临时空间' })).toBeInTheDocument()
  })

  it('把路径登记到当前会话并刷新消息', async () => {
    const sid = nextSid()
    await renderReady(sid, { messages: [] })
    registerLocalInputMock.mockResolvedValue({
      message: makeMsg(sid),
      session: sessionFor(sid),
      qc_run_id: 'qc-1',
      status: 'needs_confirmation',
    })
    const messageFetches = () =>
      fetchMock.mock.calls.filter(([url]) => String(url).includes(`/sessions/${sid}/messages`))
        .length
    const before = messageFetches()

    fireEvent.click(screen.getByRole('button', { name: '本地数据' }))
    const field = screen.getByLabelText('本地数据目录')
    fireEvent.change(field, {
      target: { value: 'D:/data/pbmc3k/hg19' },
    })
    await waitFor(() => expect(field).toHaveValue('D:/data/pbmc3k/hg19'))
    const submit = screen.getByRole('button', { name: '开始 QC' })
    expect(submit).toBeEnabled()
    fireEvent.click(submit)

    await waitFor(() =>
      expect(registerLocalInputMock).toHaveBeenCalledWith(sid, 'D:/data/pbmc3k/hg19'),
    )
    await waitFor(() => expect(messageFetches()).toBeGreaterThan(before))
  })

  it('无会话时先创建会话再登记', async () => {
    const empty = nextSid()
    const created = nextSid()
    await renderReady(empty, { messages: [], sessions: [] })
    createSessionMock.mockResolvedValue({ session: sessionFor(created) })
    registerLocalInputMock.mockResolvedValue({
      message: makeMsg(created),
      session: sessionFor(created),
      qc_run_id: 'qc-2',
      status: 'needs_confirmation',
    })

    fireEvent.click(screen.getByRole('button', { name: '本地数据' }))
    const field = screen.getByLabelText('本地数据目录')
    fireEvent.change(field, { target: { value: 'D:/data' } })
    await waitFor(() => expect(field).toHaveValue('D:/data'))
    fireEvent.click(screen.getByRole('button', { name: '开始 QC' }))

    await waitFor(() =>
      expect(createSessionMock).toHaveBeenCalledWith('本地 10x 数据', null),
    )
    await waitFor(() => expect(registerLocalInputMock).toHaveBeenCalledWith(created, 'D:/data'))
  })
})

describe('ChatPage 输入区：键位 / 停止 / 错误提示（约束 3）', () => {
  it('无会话发送：先建会话、选中并以新 id 发起流', async () => {
    const created = nextSid()
    createSessionMock.mockResolvedValue({ session: sessionFor(created) })
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
    })
    render(
      <QueryClientProvider client={client}>
        <ChatPage />
      </QueryClientProvider>,
    )
    await waitFor(() =>
      expect(client.getQueryState(queryKeys.sessions())?.status).toBe('success'),
    )
    const field = screen.getByLabelText('输入你的问题')
    fireEvent.change(field, { target: { value: '看看 PBMC' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createSessionMock).toHaveBeenCalledWith(undefined, null))
    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(created))
    await waitFor(() => expect(streamChatMock).toHaveBeenCalled())
    expect(streamChatMock.mock.calls[0][0]).toMatchObject({
      sessionId: created,
      prompt: '看看 PBMC',
    })
    expect(field).toHaveValue('')
    await waitFor(() =>
      expect(listSessionsMock.mock.calls.length).toBeGreaterThanOrEqual(2),
    )
  })

  it('无会话且新建失败：不发流、显示错误、保留输入', async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
    })
    createSessionMock.mockRejectedValue(new ApiError(500, '工作区已到期'))
    render(
      <QueryClientProvider client={client}>
        <ChatPage />
      </QueryClientProvider>,
    )
    const field = screen.getByLabelText('输入你的问题')
    fireEvent.change(field, { target: { value: '看看 PBMC' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(screen.getByText('工作区已到期')).toBeInTheDocument())
    expect(streamChatMock).not.toHaveBeenCalled()
    expect(useChatStore.getState().sessionId).toBeNull()
    expect(field).toHaveValue('看看 PBMC')
  })

  it('建会话期间重复回车只建一个会话', async () => {
    const created = nextSid()
    let releaseCreate: (value: { session: ReturnType<typeof sessionFor> }) => void = () => {}
    createSessionMock.mockImplementation(
      () =>
        new Promise((resolve) => {
          releaseCreate = resolve
        }),
    )
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
    })
    render(
      <QueryClientProvider client={client}>
        <ChatPage />
      </QueryClientProvider>,
    )
    await waitFor(() =>
      expect(client.getQueryState(queryKeys.sessions())?.status).toBe('success'),
    )
    const field = screen.getByLabelText('输入你的问题')
    fireEvent.change(field, { target: { value: '看看 PBMC' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    expect(createSessionMock).toHaveBeenCalledTimes(1)
    releaseCreate({ session: sessionFor(created) })
    await waitFor(() => expect(streamChatMock).toHaveBeenCalledTimes(1))
  })

  it('起步提示填入问题并聚焦，不自动发送或创建会话', async () => {
    await renderReady(nextSid(), { messages: [] })
    fireEvent.click(screen.getByRole('button', { name: /讨论分析方法/ }))
    const box = screen.getByRole('textbox', { name: '输入你的问题' })
    expect(box).toHaveValue('我想了解这类问题的候选分析方法，以及各自需要满足的前提和限制。')
    expect(box).toHaveFocus()
    expect(screen.getByRole('button', { name: '只读方法讨论' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    fireEvent.click(screen.getByRole('button', { name: /明确研究问题/ }))
    expect(screen.getByRole('button', { name: '只读方法讨论' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
    expect(streamChatMock).not.toHaveBeenCalled()
    expect(createSessionMock).not.toHaveBeenCalled()
  })

  it('开启只读方法讨论后发送带 discussion 标记', async () => {
    const sid = nextSid()
    await renderReady(sid)
    const toggle = screen.getByRole('button', { name: '只读方法讨论' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')

    const box = screen.getByLabelText('输入你的问题')
    fireEvent.change(box, { target: { value: '比较候选方法的前提' } })
    fireEvent.keyDown(box, { key: 'Enter' })

    await waitFor(() => expect(streamChatMock).toHaveBeenCalled())
    expect(streamChatMock.mock.calls.at(-1)?.[0]).toMatchObject({
      sessionId: sid,
      discussion: true,
    })
  })

  it('输入区随内容增高但限制高度，清空后缩回', async () => {
    await renderReady(nextSid())
    const box = screen.getByRole('textbox', { name: '输入你的问题' })
    Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 400 })
    fireEvent.change(box, { target: { value: '多行\n问题' } })
    expect(box.style.height).toBe('144px')
    Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 48 })
    fireEvent.change(box, { target: { value: '' } })
    expect(box.style.height).toBe('48px')
  })

  it('打开页面自动选中首个会话，首次拉历史带 restore=1 并渲染历史消息', async () => {
    const sid = nextSid()
    await renderReady(sid, { messages: [makeMsg(sid, { role: 'user', content: '初始问题' })] })

    expect(useChatStore.getState().sessionId).toBe(sid)
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(`/sessions/${sid}/messages?restore=1`),
      undefined,
    )
    expect(screen.getByText('初始问题')).toBeInTheDocument()
  })

  it('自动选中跳过已归档会话', async () => {
    const archivedSid = nextSid()
    const activeSid = nextSid()
    await renderReady(activeSid, {
      sessions: [
        { ...makeSummary(archivedSid, '归档会话'), archived_at: '2026-10-01T00:00:00Z' },
        makeSummary(activeSid, '活动会话'),
      ],
    })

    expect(useChatStore.getState().sessionId).toBe(activeSid)
  })

  it('Enter 发送（清空输入、进入生成态），Shift+Enter 与空输入不发送', async () => {
    const sid = nextSid()
    await renderReady(sid)
    const box = screen.getByRole<HTMLTextAreaElement>('textbox', { name: '输入你的问题' })

    // Shift+Enter：处理器不拦截（交给浏览器默认换行），绝不触发发送
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })
    expect(streamChatMock).not.toHaveBeenCalled()

    // 多行草稿原样作为 prompt
    fireEvent.change(box, { target: { value: '你好\n第二行' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(streamChatMock).toHaveBeenCalledTimes(1))
    expect(streamChatMock).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: sid, prompt: '你好\n第二行' }),
    )
    expect(box).toHaveValue('')
    expect(useChatStore.getState().busy).toBe(true)
    expect(screen.getByRole('button', { name: '停止' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '发送' })).not.toBeInTheDocument()

    // 输入已清空：回车不再重复发送
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(streamChatMock).toHaveBeenCalledTimes(1)
  })

  it('Esc 中断：等回合身份到达再请求服务端停止，busy 不被立刻关闭', async () => {
    const sid = nextSid()
    await renderReady(sid)
    let signal: AbortSignal | undefined
    let onTurnId: ((turnId: string) => void) | undefined
    streamChatMock.mockImplementation((options: { signal: AbortSignal; onTurnId?: (id: string) => void }) => {
      signal = options.signal
      onTurnId = options.onTurnId
      return new Promise<void>(() => {})
    })

    const box = screen.getByRole('textbox', { name: '输入你的问题' })
    fireEvent.change(box, { target: { value: '中断我' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(signal).toBeDefined())
    expect(signal!.aborted).toBe(false)

    fireEvent.keyDown(document.body, { key: 'Escape' })

    // 未拿到 turn_id 前 abort 本地流会留下仍占会话锁的孤儿回合，因此先记意图。
    expect(signal!.aborted).toBe(false)
    expect(screen.getByText(/正在结束当前步骤/)).toBeInTheDocument()
    // 约束 3：只置 abort，不承诺瞬时取消（busy 等 onEnd 收尾）
    expect(useChatStore.getState().busy).toBe(true)
    act(() => onTurnId?.('turn-esc'))
  })

  it('抽屉打开时 Esc 不误停正在进行的对话', async () => {
    const sid = nextSid()
    await renderReady(sid)
    let signal: AbortSignal | undefined
    streamChatMock.mockImplementation((options: { signal: AbortSignal }) => {
      signal = options.signal
      return new Promise<void>(() => {})
    })
    fireEvent.change(screen.getByRole('textbox', { name: '输入你的问题' }), { target: { value: '继续运行' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))
    await waitFor(() => expect(signal).toBeDefined())
    fireEvent.click(screen.getByRole('button', { name: '会话' }))
    const dialog = await screen.findByRole('dialog', { name: '会话导航' })
    fireEvent.keyDown(dialog, { key: 'Escape' })
    expect(signal!.aborted).toBe(false)
    expect(useChatStore.getState().busy).toBe(true)
  })

  it('生成中显示停止按钮；点击后显示诚实停止文案且 busy 不立刻关闭', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ busy: true })
      useChatStore.getState().pushTool({
        name: 'run_analysis',
        phase: 'start',
        label: '运行分析',
      })
    })

    expect(screen.getByRole('button', { name: '停止' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '发送' })).not.toBeInTheDocument()
    expect(screen.getByText('运行分析')).toBeInTheDocument()
    expect(screen.queryByText('思考中')).not.toBeInTheDocument()
    expect(screen.queryByText('生成中…')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '停止' }))

    expect(screen.getByText(/已请求停止，正在结束当前步骤/)).toBeInTheDocument()
    expect(screen.queryByText('运行分析')).not.toBeInTheDocument()
    expect(screen.queryByText('思考中')).not.toBeInTheDocument()
    expect(useChatStore.getState().busy).toBe(true)
  })

  it('发送遇 409：提示「该会话已有任务在进行」', async () => {
    const sid = nextSid()
    await renderReady(sid)
    streamChatMock.mockImplementation(() =>
      Promise.reject(new ApiError(409, '该会话已有任务在进行')),
    )

    const box = screen.getByRole('textbox', { name: '输入你的问题' })
    fireEvent.change(box, { target: { value: '跑个分析' } })
    fireEvent.keyDown(box, { key: 'Enter' })

    await waitFor(() => expect(screen.getByText('该会话已有任务在进行')).toBeInTheDocument())
    expect(useChatStore.getState().busy).toBe(false)
  })

  it('超 30s 无 store 事件时提示「仍在执行，可能耗时较久」', async () => {
    const sid = nextSid()
    await renderReady(sid)
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout', 'Date'] })

    act(() => {
      useChatStore.setState({ busy: true })
      useChatStore.getState().pushTool({
        name: 'run_analysis',
        phase: 'start',
        label: '运行分析',
      })
    })
    expect(screen.getByText('运行分析')).toBeInTheDocument()
    expect(screen.queryByText(/仍在执行，可能耗时较久/)).not.toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(30_000)
    })
    expect(screen.getByText(/仍在执行，可能耗时较久/)).toBeInTheDocument()
    expect(screen.queryByText('运行分析')).not.toBeInTheDocument()
  })

  it('文献检索结束后展示证据条数，不残留进行中文案', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ busy: true })
    })

    act(() => {
      useChatStore.getState().pushTool({
        name: 'search_knowledge',
        phase: 'start',
        label: '检索文献',
      })
    })
    expect(screen.getByText('检索文献')).toBeInTheDocument()
    expect(screen.queryByText('准备回答')).not.toBeInTheDocument()

    act(() => {
      useChatStore.getState().pushTool({
        name: 'search_knowledge',
        phase: 'end',
        label: '检索文献',
        count: 3,
      })
    })
    expect(screen.getByText('检索文献：3 条证据')).toBeInTheDocument()
    expect(screen.queryByText('检索文献')).not.toBeInTheDocument()

    act(() => {
      useChatStore.setState({ busy: false })
    })
    expect(screen.queryByText('检索文献：3 条证据')).not.toBeInTheDocument()
  })
})

describe('ChatPage 约束落点（1/2）', () => {
  it('约束1：空内容助手消息显示兜底，点重试用最后一条用户消息重发', async () => {
    const sid = nextSid()
    const user = makeMsg(sid, { role: 'user', content: '上次问题' })
    const empty = makeMsg(sid, { role: 'assistant', content: '' })
    await renderReady(sid, { messages: [user, empty] })

    expect(screen.getByText(EMPTY_FALLBACK)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    await waitFor(() =>
      expect(streamChatMock).toHaveBeenCalledWith(
        expect.objectContaining({ sessionId: sid, prompt: '上次问题' }),
      ),
    )
  })

  it('发送请求不再带模式字段', async () => {
    const sid = nextSid()
    await renderReady(sid)
    const box = screen.getByPlaceholderText(/描述你的数据/)
    fireEvent.change(box, { target: { value: 'Which markers identify exhausted T cells?' } })
    fireEvent.keyDown(box, { key: 'Enter' })

    await waitFor(() => expect(streamChatMock).toHaveBeenCalled())
    expect(streamChatMock.mock.calls.at(-1)?.[0]).not.toHaveProperty('mode')
    expect(streamChatMock.mock.calls.at(-1)?.[0]).not.toHaveProperty('discussion')
  })

  it('重试重发最后一条用户消息，不再携带模式', async () => {
    const sid = nextSid()
    const user = makeMsg(sid, { role: 'user', content: '普通问题' })
    const emptyReply = makeMsg(sid, { role: 'assistant', content: '' })
    await renderReady(sid, { messages: [user, emptyReply] })

    fireEvent.click(screen.getByRole('button', { name: '重试' }))

    await waitFor(() =>
      expect(streamChatMock).toHaveBeenCalledWith(
        expect.objectContaining({ sessionId: sid, prompt: '普通问题' }),
      ),
    )
    expect(streamChatMock.mock.calls.at(-1)?.[0]).not.toHaveProperty('mode')
  })

  it('约束2：过程条为 end 时输入区仍是生成态，不出现「已完成」', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({
        busy: true,
        tools: [{ name: 'run_analysis', phase: 'end', label: '已完成' }],
      })
    })

    expect(screen.getByRole('button', { name: '停止' })).toBeInTheDocument()
    expect(screen.getByText('思考中')).toBeInTheDocument()
    expect(screen.queryByText('生成中…')).not.toBeInTheDocument()
    expect(screen.queryByText(/已完成/)).not.toBeInTheDocument()
    expect(useChatStore.getState().busy).toBe(true)
  })

  it('soft_warn 恢复后只显示一条压缩提醒横幅（不在 ChatPage 重复渲染）', async () => {
    const sid = nextSid()
    await renderReady(sid, { extra: { soft_warn: true } })

    expect(await screen.findByText(/上下文接近压缩阈值/)).toBeInTheDocument()
    expect(screen.getAllByText(/上下文接近压缩阈值/)).toHaveLength(1)
    expect(screen.getByText(/上下文接近压缩阈值/)).toHaveClass('motion-fade')
  })

  it('历史在生成期间返回时，结束后仍会 hydrate 一次', async () => {
    const sid = nextSid()
    const messages = [makeMsg(sid)]
    seedMessages(sid, messages)
    listSessionsMock.mockResolvedValue({ sessions: [makeSummary(sid)] })
    let release: (() => void) | undefined
    fetchMock.mockImplementation((url: unknown) => {
      if (!String(url).includes(`/sessions/${sid}/messages`)) return routeFetch(url)
      return new Promise((resolve) => {
        release = () =>
          resolve({ ok: true, status: 200, json: async () => payloads.get(sid) })
      })
    })

    render(
      <QueryClientProvider
        client={new QueryClient({
          defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
        })}
      >
        <ChatPage />
      </QueryClientProvider>,
    )

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sid))
    act(() => useChatStore.setState({ busy: true }))
    await waitFor(() => expect(release).toBeTypeOf('function'))
    act(() => release?.())
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(useChatStore.getState().history).toEqual([])

    act(() => useChatStore.setState({ busy: false }))
    await waitFor(() => expect(useChatStore.getState().history).toEqual(messages))
  })

  it('历史消息的图表渲染进 charts-slot（ChartBlock 接线）', async () => {
    const sid = nextSid()
    const withChart = makeMsg(sid, {
      content: '',
      results: { charts: [{ type: 'image', image_b64: 'eHl6' }] },
    })
    await renderReady(sid, { messages: [withChart] })

    const slot = screen.getByTestId('charts-slot')
    expect(within(slot).getByTestId('chart-image')).toBeInTheDocument()
  })
})

describe('ChatPage 确认卡片接线', () => {
  it('确认卡出现时允许自身收缩滚动，给输入区保留空间', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))

    const dock = screen.getByTestId('confirm-dock')
    expect(dock).toHaveClass('min-h-0', 'shrink', 'overflow-y-auto')
    expect(dock).not.toHaveClass('shrink-0')
    expect(screen.getByRole('button', { name: '发送' })).toBeInTheDocument()
  })

  it('?restore=1 恢复：pending 脚本按顶层 pending_script 转 expired 并挂回卡片', async () => {
    const sid = nextSid()
    const embedded: PendingScript = {
      script: 'x <- 1',
      analysis_type: 'bulk_de',
      params: {},
      method_context: null,
      user_request: '跑差异',
      status: 'pending',
    }
    const restored: PendingScript = { ...embedded, status: 'expired' }
    const holder = makeMsg(sid, { content: '请确认脚本', pending_script: embedded })
    await renderReady(sid, { messages: [holder], extra: { pending_script: restored } })

    expect(screen.getByTestId('script-card')).toHaveTextContent('已过期（会话已恢复，需重新发起）')
    expect(screen.queryByRole('button', { name: '执行脚本' })).not.toBeInTheDocument()
    expect(useChatStore.getState().scriptCard?.message_id).toBe(holder.id)
  })

  it('同会话历史重拉保留 pending 脚本卡', async () => {
    const sid = nextSid()
    const client = await renderReady(sid)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))

    await act(() => client.invalidateQueries({ queryKey: queryKeys.messages(sid) }))

    await waitFor(() => expect(useChatStore.getState().history.length).toBeGreaterThan(0))
    expect(useChatStore.getState().scriptCard?.message_id).toBe(7)
    expect(screen.getByTestId('script-card')).toBeInTheDocument()
  })

  it('脚本确认成功：按 action 回写 status（confirmed）', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ scriptCard: pendingCard() })
    })
    confirmActionMock.mockResolvedValue({ message: makeMsg(sid) })

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))

    await waitFor(() =>
      expect(confirmActionMock).toHaveBeenCalledWith({
        session_id: sid,
        action: 'script_confirm',
        message_id: 7,
      }),
    )
    await waitFor(() => expect(useChatStore.getState().scriptCard?.status).toBe('confirmed'))
    expect(screen.getByText('已确认执行')).toBeInTheDocument()
  })

  it('脚本确认成功：后端返回的助手消息立即进入历史', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ scriptCard: pendingCard() })
    })
    confirmActionMock.mockResolvedValue({
      message: makeMsg(sid, { content: '脚本执行完成：差异表达结果已保存' }),
    })

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))

    await waitFor(() =>
      expect(screen.getByTestId('message-list').textContent).toContain(
        '脚本执行完成：差异表达结果已保存',
      ),
    )
  })


  it('脚本确认失败展示后端 detail，再次提交先清错误并可成功', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ scriptCard: pendingCard() })
    })
    confirmActionMock.mockRejectedValueOnce(new ApiError(409, '该会话已有任务在进行'))
    confirmActionMock.mockResolvedValue({ message: makeMsg(sid) })

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))
    await waitFor(() => expect(screen.getByText('该会话已有任务在进行')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))
    await waitFor(() => expect(confirmActionMock).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(useChatStore.getState().scriptCard?.status).toBe('confirmed'))
    expect(screen.queryByText('该会话已有任务在进行')).not.toBeInTheDocument()
  })

  it('换卡（hydrate 恢复新卡）时清掉上一张卡的失败错误', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))
    confirmActionMock.mockRejectedValueOnce(new ApiError(409, '该会话已有任务在进行'))

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))
    await waitFor(() => expect(screen.getByText('该会话已有任务在进行')).toBeInTheDocument())

    act(() => {
      useChatStore.getState().setScriptCard(pendingCard({ message_id: 8, script: 'y <- 2' }))
    })

    await waitFor(() =>
      expect(screen.queryByText('该会话已有任务在进行')).not.toBeInTheDocument(),
    )
    expect(useChatStore.getState().scriptCard?.status).toBe('pending')
    expect(screen.getByRole('button', { name: '执行脚本' })).toBeEnabled()
  })

  it('提交后切会话：旧确认成功不写新卡，只清确认状态', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))
    let resolveConfirm!: (value: { message: WireMessage }) => void
    confirmActionMock.mockReturnValue(
      new Promise<{ message: WireMessage }>((resolve) => {
        resolveConfirm = resolve
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))

    const otherSid = nextSid()
    const pendingB: PendingScript = {
      script: 'y <- 2',
      analysis_type: null,
      params: {},
      method_context: null,
      user_request: '另一个分析',
      status: 'pending',
    }
    const holderB = makeMsg(otherSid, { pending_script: pendingB })
    seedMessages(otherSid, [holderB], { pending_script: pendingB })
    act(() => useChatStore.getState().setSession(otherSid, []))
    await waitFor(() => expect(screen.getByText('y <- 2')).toBeInTheDocument())

    await act(async () => {
      resolveConfirm({ message: makeMsg(sid) })
    })

    expect(useChatStore.getState().scriptCard?.message_id).toBe(holderB.id)
    expect(useChatStore.getState().scriptCard?.status).toBe('pending')
    expect(screen.queryByText('已确认执行')).not.toBeInTheDocument()
  })

  it('旧会话确认迟到时不清除新会话仍在途的提交态', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    await renderReady(sidA)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))
    let resolveA!: (value: { message: WireMessage }) => void
    let resolveB!: (value: { message: WireMessage }) => void
    confirmActionMock
      .mockImplementationOnce(
        () =>
          new Promise<{ message: WireMessage }>((resolve) => {
            resolveA = resolve
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<{ message: WireMessage }>((resolve) => {
            resolveB = resolve
          }),
      )

    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))

    const pendingB: PendingScript = {
      script: 'y <- 2',
      analysis_type: null,
      params: {},
      method_context: null,
      user_request: 'B 分析',
      status: 'pending',
    }
    const holderB = makeMsg(sidB, { pending_script: pendingB })
    seedMessages(sidB, [holderB], { pending_script: pendingB })
    act(() => useChatStore.getState().setSession(sidB, []))
    await waitFor(() => expect(screen.getByText('y <- 2')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: '执行脚本' }))
    await waitFor(() => expect(confirmActionMock).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('button', { name: '执行脚本' })).toBeDisabled()

    await act(async () => {
      resolveA({ message: makeMsg(sidA) })
    })

    expect(screen.getByRole('button', { name: '执行脚本' })).toBeDisabled()
    expect(useChatStore.getState().scriptCard?.status).toBe('pending')
    await act(async () => {
      resolveB({ message: makeMsg(sidB) })
    })
    await waitFor(() => expect(useChatStore.getState().scriptCard?.status).toBe('confirmed'))
  })

  it('脚本确认在途时出现数据卡：不重置提交态', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => useChatStore.setState({ scriptCard: pendingCard() }))
    let resolveConfirm!: (value: { message: WireMessage }) => void
    confirmActionMock.mockReturnValue(
      new Promise<{ message: WireMessage }>((resolve) => {
        resolveConfirm = resolve
      }),
    )

    const button = screen.getByRole('button', { name: '执行脚本' })
    fireEvent.click(button)
    expect(button).toBeDisabled()

    act(() => {
      useChatStore.setState({
        dataCard: { message_id: 99, candidates: [], query: 'q', message: '候选' },
      })
    })
    expect(button).toBeDisabled()

    await act(async () => {
      resolveConfirm({ message: makeMsg(sid) })
    })
  })

  it('点确认后立即锁定，请求在途时重复点击只提交一次', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ scriptCard: pendingCard() })
    })
    let resolveConfirm!: (value: { message: WireMessage }) => void
    confirmActionMock.mockReturnValue(
      new Promise<{ message: WireMessage }>((resolve) => {
        resolveConfirm = resolve
      }),
    )

    const button = screen.getByRole('button', { name: '执行脚本' })
    fireEvent.click(button)
    expect(button).toBeDisabled()
    expect(screen.getByText(/已提交/)).toBeInTheDocument()
    fireEvent.click(button)
    fireEvent.click(button)
    expect(confirmActionMock).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolveConfirm({ message: makeMsg(sid) })
    })
    await waitFor(() => expect(useChatStore.getState().scriptCard?.status).toBe('confirmed'))
  })

  it('数据确认成功：调用 confirmAction 后清除数据卡', async () => {
    const sid = nextSid()
    await renderReady(sid)
    const dataCard: DataCardPayload = {
      message_id: 1,
      candidates: [
        {
          source: 'GEO',
          asset_id: 'GSE1',
          title: '数据集1',
          asset_type: 'series',
          reason: '相关',
          description: '',
          metadata: {},
        },
      ],
      query: 'GSE1',
      message: '找到 1 个候选',
    }
    act(() => {
      useChatStore.setState({ dataCard })
    })
    confirmActionMock.mockResolvedValue({ message: makeMsg(sid) })

    fireEvent.click(screen.getByRole('button', { name: '使用此数据集' }))

    await waitFor(() =>
      expect(confirmActionMock).toHaveBeenCalledWith({
        session_id: sid,
        action: 'data_confirm',
        source: 'GEO',
        asset_id: 'GSE1',
        query: 'GSE1',
      }),
    )
    await waitFor(() => expect(screen.queryByTestId('data-card')).not.toBeInTheDocument())
    expect(useChatStore.getState().dataCard).toBeNull()
  })

  it('重新生成：用 pending_script.user_request 再发一轮', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ scriptCard: pendingCard({ user_request: '重新跑差异分析' }) })
    })

    fireEvent.click(screen.getByRole('button', { name: '重新生成' }))

    await waitFor(() =>
      expect(streamChatMock).toHaveBeenCalledWith(
        expect.objectContaining({ prompt: '重新跑差异分析', sessionId: sid }),
      ),
    )
  })
})

describe('ChatPage 轮次结束刷新侧栏', () => {
  it('一轮结束（busy 回到空闲）后重新拉取会话列表', async () => {
    const sid = nextSid()
    await renderReady(sid)
    await waitFor(() => expect(listSessionsMock).toHaveBeenCalledTimes(1))

    act(() => useChatStore.setState({ busy: true }))
    act(() => useChatStore.setState({ busy: false }))

    await waitFor(() => expect(listSessionsMock).toHaveBeenCalledTimes(2))
  })

  it('空闲状态变化不触发重取（只在忙碌→空闲边界刷新）', async () => {
    const sid = nextSid()
    await renderReady(sid)
    await waitFor(() => expect(listSessionsMock).toHaveBeenCalledTimes(1))

    act(() => useChatStore.setState({ busy: false }))
    act(() => useChatStore.setState({ busy: true }))

    expect(listSessionsMock).toHaveBeenCalledTimes(1)
  })

  it('一轮结束时不清空确认卡与输入草稿', async () => {
    const sid = nextSid()
    await renderReady(sid)
    act(() => {
      useChatStore.setState({ busy: true, scriptCard: pendingCard(), draft: '未发出的草稿' })
    })

    act(() => useChatStore.setState({ busy: false }))

    await waitFor(() => expect(listSessionsMock).toHaveBeenCalledTimes(2))
    const state = useChatStore.getState()
    expect(state.scriptCard?.message_id).toBe(7)
    expect(state.draft).toBe('未发出的草稿')
  })
})

describe('ChatPage 会话列表接线', () => {
  it('切换活动会话会中止旧流并清空旧会话的生成与会话状态', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    await renderReady(sidA, {
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
    })
    let oldSignal: AbortSignal | undefined
    streamChatMock.mockImplementation((options: { signal: AbortSignal }) => {
      oldSignal = options.signal
      return new Promise<void>(() => {})
    })

    act(() => {
      useChatStore.setState({
        draft: '旧草稿',
        scriptCard: pendingCard(),
        softWarn: true,
      })
    })
    const box = screen.getByRole('textbox', { name: '输入你的问题' })
    fireEvent.change(box, { target: { value: '旧会话任务' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(oldSignal).toBeDefined())

    fireEvent.click(screen.getByRole('button', { name: /^乙会话/ }))

    expect(oldSignal!.aborted).toBe(true)
    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidB))
    const state = useChatStore.getState()
    expect(state.busy).toBe(false)
    expect(state.history).toEqual([])
    expect(state.draft).toBe('')
    expect(state.scriptCard).toBeNull()
    expect(state.softWarn).toBe(false)
  })

  it('切走后在缓存历史返回前切回，仍会重新 hydrate 同一会话缓存', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    const historyA = [makeMsg(sidA, { role: 'user', content: 'A 缓存历史' })]
    await renderReady(sidA, {
      messages: historyA,
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
    })
    fetchMock.mockImplementation((url: unknown) => {
      if (String(url).includes(`/sessions/${sidB}/messages`)) {
        return new Promise(() => {})
      }
      return routeFetch(url)
    })

    fireEvent.click(screen.getByRole('button', { name: /^乙会话/ }))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining(`/sessions/${sidB}/messages?restore=1`),
        undefined,
      ),
    )
    expect(useChatStore.getState().history).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: /^甲会话/ }))

    await waitFor(() => expect(useChatStore.getState().history).toEqual(historyA))
    expect(useChatStore.getState().sessionId).toBe(sidA)
  })

  it('切换会话复位只读方法讨论模式', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    await renderReady(sidA, {
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
    })
    const toggle = screen.getByRole('button', { name: '只读方法讨论' })
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: /^乙会话/ }))

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidB))
    expect(screen.getByRole('button', { name: '只读方法讨论' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
  })

  it('点击侧栏会话：切换活动会话并为新会话首次拉历史（带 restore=1）', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    await renderReady(sidA, {
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
      messages: [makeMsg(sidA, { role: 'user', content: 'A 的问题' })],
    })

    fireEvent.click(screen.getByRole('button', { name: /^乙会话/ }))

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidB))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining(`/sessions/${sidB}/messages?restore=1`),
        undefined,
      ),
    )
  })

  it('新建会话：切到新会话并刷新会话列表', async () => {
    const sid = nextSid()
    await renderReady(sid)
    createSessionMock.mockResolvedValue({
      session: {
        id: 'fresh-1',
        title: '新会话',
        created_at: '2026-10-01T00:00:00Z',
        updated_at: '2026-10-01T00:00:00Z',
        summary: null,
        summary_upto: 0,
        downloaded_assets: [],
        project_id: null,
        pinned: false,
        archived_at: null,
      },
    })

    fireEvent.click(screen.getByRole('button', { name: '新建会话' }))

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe('fresh-1'))
    await waitFor(() => expect(listSessionsMock.mock.calls.length).toBeGreaterThanOrEqual(2))
  })

  it('删除当前会话：自动切到第一个剩余会话', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    deleteSessionMock.mockResolvedValue({ deleted: sidA })
    await renderReady(sidA, {
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
    })

    fireEvent.click(screen.getByRole('button', { name: '删除 甲会话' }))
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }))

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidB))
  })

  it('删光会话：清空当前会话状态', async () => {
    const sid = nextSid()
    deleteSessionMock.mockResolvedValue({ deleted: sid })
    await renderReady(sid)
    act(() => {
      useChatStore.setState({
        draft: '待清理草稿',
        tools: [{ name: 'run_analysis', phase: 'start', label: '执行中' }],
        scriptCard: pendingCard(),
        softWarn: true,
      })
    })

    fireEvent.click(screen.getByRole('button', { name: '删除 测试会话' }))
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }))

    await waitFor(() => expect(useChatStore.getState().sessionId).toBeNull())
    const state = useChatStore.getState()
    expect(state.history).toEqual([])
    expect(state.draft).toBe('')
    expect(state.busy).toBe(false)
    expect(state.tools).toEqual([])
    expect(state.scriptCard).toBeNull()
    expect(state.dataCard).toBeNull()
    expect(state.softWarn).toBe(false)
  })

  it('从运行详情装入同源簇资料：仍需用户发问，发送时带完整 cluster_context', async () => {
    const sid = nextSid()
    const preview: ClusterPreview = {
      identity: {
        project_id: 'p1',
        session_id: sid,
        run_id: 'r1',
        cluster_attempt_id: 'a1',
        marker_attempt_id: 'm1',
        cluster_id: '0',
        review_id: '0123456789abcdef0123456789abcdef',
      },
      summary: '以下是单簇资料\n- 聚类簇：0',
      version: 'a'.repeat(64),
      recipient: {
        provider: 'openai',
        model: 'gpt-x',
        endpoint: 'b'.repeat(16),
        endpoint_label: 'api.example.com',
      },
    }
    stageClusterPreview(sid, preview, 'local')
    await renderReady(sid, { messages: [] })

    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('输入你的问题'), { target: { value: '讨论这个簇' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(streamChatMock).toHaveBeenCalled())
    const options = streamChatMock.mock.calls.at(-1)?.[0] as {
      discussion?: boolean
      clusterContext?: unknown
    }
    expect(options.discussion).toBe(true)
    expect(options.clusterContext).toEqual({
      ...preview.identity,
      version: preview.version,
      recipient: preview.recipient,
    })
    await waitFor(() => expect(screen.queryByText(/已装入所选簇资料/)).not.toBeInTheDocument())
  })

  it('切换会话清除待发簇资料', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    stageClusterPreview(sidA, clusterPreviewFor(sidA), 'local')
    await renderReady(sidA, {
      messages: [],
      sessions: [makeSummary(sidA, '甲会话'), makeSummary(sidB, '乙会话')],
    })
    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /^乙会话/ }))
    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidB))
    expect(screen.queryByText(/已装入所选簇资料/)).not.toBeInTheDocument()
  })

  it('已有其他活动会话时仍按运行入口切到原会话并装入簇资料', async () => {
    const sidOld = nextSid()
    const sidTarget = nextSid()
    stageClusterPreview(sidTarget, clusterPreviewFor(sidTarget), 'local')
    useChatStore.setState({ sessionId: sidOld, history: [] })
    window.history.replaceState({}, '', `/workspace?session=${sidTarget}`)

    await renderReady(sidTarget, {
      messages: [],
      sessions: [makeSummary(sidOld, '旧会话'), makeSummary(sidTarget, '目标会话')],
    })

    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidTarget))
    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()
  })

  it('用户手动切走后清弃尚未消费的旧暂存，稍后回到旧会话也不复活', async () => {
    const sidA = nextSid()
    const sidB = nextSid()
    stageClusterPreview(sidA, clusterPreviewFor(sidA), 'local')
    useChatStore.setState({ sessionId: sidB, history: [] })
    await renderReady(sidB, {
      messages: [],
      sessions: [makeSummary(sidB, '乙会话'), makeSummary(sidA, '甲会话')],
    })
    expect(screen.queryByText(/已装入所选簇资料/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /^甲会话/ }))
    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidA))
    expect(screen.queryByText(/已装入所选簇资料/)).not.toBeInTheDocument()
  })

  it('版本冲突保留已输入问题并提示重新预览', async () => {
    const sid = nextSid()
    stageClusterPreview(sid, clusterPreviewFor(sid), 'local')
    await renderReady(sid, { messages: [] })
    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()
    streamChatMock.mockImplementationOnce(() =>
      Promise.reject(new ApiError(409, '所选簇资料版本已变化，请重新预览')),
    )

    fireEvent.change(screen.getByLabelText('输入你的问题'), { target: { value: '讨论这个簇' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() =>
      expect(useChatStore.getState().notice?.text).toContain('请回到运行详情重新预览'),
    )
    expect(screen.getByLabelText('输入你的问题')).toHaveValue('讨论这个簇')
    expect(screen.queryByText(/已装入所选簇资料/)).not.toBeInTheDocument()
    expect(
      useChatStore.getState().history.some(
        (message) => message.role === 'user' && message.content === '讨论这个簇',
      ),
    ).toBe(false)
  })

  it('普通回合不携带所选簇附件', async () => {
    const sid = nextSid()
    await renderReady(sid, { messages: [] })
    fireEvent.change(screen.getByLabelText('输入你的问题'), { target: { value: '普通问题' } })
    fireEvent.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(streamChatMock).toHaveBeenCalled())
    expect(
      (streamChatMock.mock.calls.at(-1)?.[0] as { clusterContext?: unknown }).clusterContext,
    ).toBeUndefined()
  })

  it('StrictMode 且 sessions 迟到时，从运行进入原会话仍保留附件与讨论模式', async () => {
    const sidOld = nextSid()
    const sidTarget = nextSid()
    stageClusterPreview(sidTarget, clusterPreviewFor(sidTarget), 'local')
    seedMessages(sidTarget, [])
    useChatStore.setState({ sessionId: sidOld, history: [] })
    window.history.replaceState({}, '', `/workspace?session=${sidTarget}`)
    listProjectsMock.mockResolvedValue({ projects: [] })
    let releaseSessions!: (value: { sessions: SessionSummary[] }) => void
    listSessionsMock.mockReturnValue(
      new Promise<{ sessions: SessionSummary[] }>((resolve) => {
        releaseSessions = resolve
      }),
    )

    render(
      <StrictMode>
        <QueryClientProvider
          client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
        >
          <ChatPage />
        </QueryClientProvider>
      </StrictMode>,
    )

    await act(async () => {
      releaseSessions({
        sessions: [makeSummary(sidOld, '旧会话'), makeSummary(sidTarget, '目标会话')],
      })
    })
    await waitFor(() => expect(useChatStore.getState().sessionId).toBe(sidTarget))
    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '只读方法讨论' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('StrictMode 重跑同源活动会话 effect 时保留附件与讨论模式', async () => {
    const sid = nextSid()
    stageClusterPreview(sid, clusterPreviewFor(sid), 'local')
    seedMessages(sid, [])
    useChatStore.setState({ sessionId: sid, history: [] })
    window.history.replaceState({}, '', '/workspace')
    listProjectsMock.mockResolvedValue({ projects: [] })
    listSessionsMock.mockResolvedValue({ sessions: [makeSummary(sid)] })

    render(
      <StrictMode>
        <QueryClientProvider
          client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
        >
          <ChatPage />
        </QueryClientProvider>
      </StrictMode>,
    )

    expect(await screen.findByText(/已装入所选簇资料/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '只读方法讨论' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('切到目标会话时清弃其他会话的旧暂存，稍后不会复活', async () => {
    const sidStale = nextSid()
    const sidOld = nextSid()
    const sidTarget = nextSid()
    stageClusterPreview(sidStale, clusterPreviewFor(sidStale), 'local')
    useChatStore.setState({ sessionId: sidOld, history: [] })
    window.history.replaceState({}, '', `/workspace?session=${sidTarget}`)
    await renderReady(sidTarget, {
      messages: [makeMsg(sidTarget, { role: 'user', content: '目标历史' })],
      sessions: [makeSummary(sidTarget, '目标会话'), makeSummary(sidOld, '旧会话')],
    })

    expect(useChatStore.getState().sessionId).toBe(sidTarget)
    expect(takeClusterPreview('Stale')).toBeNull()
    expect(takeClusterPreview(sidStale)).toBeNull()
  })
})
