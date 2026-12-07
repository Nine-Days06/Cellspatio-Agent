import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/lib/api'
import { resumeTurn, stopTurn, streamChat, type EndReason, type SseEvent } from '@/lib/sse'
import { readPendingTurn, writePendingTurn } from '@/lib/turnResume'
import { createChatStore, REASONING_CHAR_LIMIT, useChatStore } from '@/store/chat'
import type { DataCardPayload, ScriptCardPayload, WireMessage } from '@/lib/types'

// 只替换 streamChat（send 依赖它），其余 sse 导出保持真实实现
vi.mock('@/lib/sse', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/sse')>()),
  streamChat: vi.fn(),
  resumeTurn: vi.fn(),
  stopTurn: vi.fn(),
}))

function assistant(overrides: Partial<WireMessage> = {}): WireMessage {
  return {
    id: 1,
    session_id: 's1',
    seq: 1,
    role: 'assistant',
    content: '你好',
    timestamp: '2026-09-30T00:00:00',
    results: null,
    pending_script: null,
    ...overrides,
  }
}

/** 拦下一次 streamChat：回调/信号交给测试手动驱动，release 放行挂起的 send。 */
interface StreamCtl {
  onEvent?: (event: SseEvent) => void
  onEnd?: (reason: EndReason) => void
  onTurnId?: (turnId: string) => void
  signal?: AbortSignal
}

function holdStream(): { ctl: StreamCtl; release: () => void } {
  const ctl: StreamCtl = {}
  let release = () => {}
  const gate = new Promise<void>((resolve) => {
    release = () => resolve(undefined)
  })
  vi.mocked(streamChat).mockImplementationOnce((options) => {
    ctl.onEvent = options.onEvent
    ctl.onEnd = options.onEnd
    ctl.onTurnId = options.onTurnId
    ctl.signal = options.signal
    return gate
  })
  return { ctl, release: () => release() }
}

beforeEach(() => {
  useChatStore.setState(useChatStore.getInitialState(), true)
  vi.mocked(streamChat).mockReset()
  vi.mocked(resumeTurn).mockReset()
  vi.mocked(stopTurn).mockReset()
  vi.mocked(stopTurn).mockResolvedValue(undefined)
  sessionStorage.clear()
})

describe('turn 生命周期', () => {
  it('beginTurn 置 busy=true、清空草稿并追加用户消息', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('跑差异表达')

    const s = useChatStore.getState()
    expect(s.busy).toBe(true)
    expect(s.draft).toBe('')
    expect(s.history.at(-1)).toMatchObject({ role: 'user', content: '跑差异表达' })
  })

  it('appendDelta 累积流式草稿', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendDelta('正在')
    store.appendDelta('处理')

    expect(useChatStore.getState().draft).toBe('正在处理')
  })

  it('约束2：只收到 tool_status start 不足以关闭 busy', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushTool({ name: 'run_analysis', phase: 'start', label: '运行分析' })
    store.appendDelta('中间文本')
    store.pushTool({ name: 'run_analysis', phase: 'end', label: '运行分析' })

    expect(useChatStore.getState().busy).toBe(true)
  })

  it('endTurn 才关闭 busy，并清空过程条', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushTool({ name: 'run_analysis', phase: 'start', label: '运行分析' })

    useChatStore.getState().endTurn('done')

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.tools).toHaveLength(0)
    expect(s.draft).toBe('')
  })

  it('beginTurn 清空上一轮的过程条', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('第一轮')
    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })
    useChatStore.getState().endTurn('done')

    useChatStore.getState().beginTurn('第二轮')

    expect(useChatStore.getState().tools).toEqual([])
  })

  it('中断收尾不写模式字段', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('TP53 在癌症中的作用？')
    store.appendDelta('半句')

    useChatStore.getState().endTurn('aborted')

    expect(useChatStore.getState().history.at(-1)?.results).toBeNull()
  })

  it('同一阶段重复开始只保留一条', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })
    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })

    expect(useChatStore.getState().tools).toEqual([
      { name: 'search_knowledge', phase: 'start', label: '检索文献' },
    ])
  })

  it('同一阶段结束后迟到的 start 不会让它重新显示', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })
    store.pushTool({ name: 'search_knowledge', phase: 'end', label: '检索文献' })

    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })

    expect(useChatStore.getState().tools).toEqual([
      { name: 'search_knowledge', phase: 'end', label: '检索文献' },
    ])
  })

  it('failTurn 关闭 busy 并写入错误提示', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')

    useChatStore.getState().failTurn('LLM 调用失败')

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.notice).toEqual({ kind: 'error', text: 'LLM 调用失败' })
  })

  it('failTurn 保留出错前已生成的文本', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendDelta('已生成一半')

    useChatStore.getState().failTurn('上游超时')

    const s = useChatStore.getState()
    expect(s.draft).toBe('')
    expect(s.history.at(-1)).toMatchObject({ role: 'assistant', content: '已生成一半' })
    expect(s.notice).toEqual({ kind: 'error', text: '上游超时' })
  })

  it('收尾幂等：endTurn 之后再 endTurn 不改变状态', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    useChatStore.getState().endTurn('done')
    useChatStore.getState().failTurn('不该出现')

    expect(useChatStore.getState().notice).toBeNull()
  })

  it('aborted 收尾后写入诚实提示（由 ChatPage 覆盖文案亦可）', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendDelta('已生成一半')

    useChatStore.getState().endTurn('aborted')

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.history.at(-1)).toMatchObject({ role: 'assistant', content: '已生成一半' })
    expect(s.notice).toEqual({ kind: 'info', text: '已停止，保留已生成的部分回答。' })
  })
})

describe('思考增量', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('reasoning 事件只进思考草稿，不混入正文', async () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    const { ctl, release } = holdStream()

    const pending = store.send('问题')
    ctl.onEvent?.({ type: 'delta', text: '先思考', source: 'reasoning' })
    ctl.onEvent?.({ type: 'delta', text: '正式' })

    const s = useChatStore.getState()
    expect(s.reasoning.text).toBe('先思考')
    expect(s.draft).toBe('正式')
    expect(s.reasoning.startedAt).toBeNull()
    expect(s.reasoning.elapsedMs).toBeGreaterThanOrEqual(0)

    ctl.onEnd?.('done')
    release()
    await pending
  })

  it('工具调用暂停计时，新思考只累计实际思考时长', () => {
    vi.useFakeTimers()
    vi.setSystemTime(0)
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('第一段')
    vi.setSystemTime(2000)
    store.pushTool({ name: 'search_knowledge', phase: 'start', label: '检索文献' })
    const paused = useChatStore.getState().reasoning
    expect(paused.startedAt).toBeNull()
    expect(paused.elapsedMs).toBe(2000)

    vi.setSystemTime(10000)
    store.appendReasoning('第二段')
    vi.setSystemTime(13000)
    store.appendDelta('正式回答')

    const s = useChatStore.getState()
    expect(s.reasoning.text).toBe('第一段第二段')
    expect(s.reasoning.startedAt).toBeNull()
    // 2 秒第一段 + 3 秒第二段；中间 8 秒工具等待不计入。
    expect(s.reasoning.elapsedMs).toBe(5000)
  })

  it('思考超过上限后截断并停止追加', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('甲'.repeat(REASONING_CHAR_LIMIT))
    store.appendReasoning('不应进入')

    const s = useChatStore.getState()
    expect(s.reasoning.text).toHaveLength(REASONING_CHAR_LIMIT)
    expect(s.reasoning.truncated).toBe(true)
    expect(s.reasoning.text.endsWith('不应进入')).toBe(false)
  })

  it('done 后把思考挂到刚落库的消息 id 上，下一轮清空', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('思考内容')
    store.finalizeTurn(assistant({ id: 7 }))
    store.endTurn('done')

    expect(useChatStore.getState().reasoning.messageId).toBe(7)
    expect(useChatStore.getState().reasoning.text).toBe('思考内容')

    useChatStore.getState().beginTurn('下一轮')
    expect(useChatStore.getState().reasoning.text).toBe('')
    expect(useChatStore.getState().reasoning.messageId).toBeNull()
  })

  it('仅思考时停止，也保留部分消息并挂上思考', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('还没开始回答')
    store.endTurn('aborted')

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.history.at(-1)).toMatchObject({ role: 'assistant', content: '' })
    expect(s.reasoning.messageId).toBe(s.history.at(-1)?.id)
    expect(s.reasoning.text).toBe('还没开始回答')
    expect(s.notice).toEqual({ kind: 'info', text: '已停止，已保留本次思考。' })
  })

  it('失败且没有正文时清空思考，避免残留到下一轮', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('失败的思考')
    store.failTurn('上游超时')

    const s = useChatStore.getState()
    expect(s.reasoning.text).toBe('')
    expect(s.reasoning.startedAt).toBeNull()
    expect(s.reasoning.messageId).toBeNull()
  })

  it('用户手动展开后，正文开始不会自动收起；未手动时会被收起', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendReasoning('思考')

    // 默认折叠；模拟调用方曾经自动展开。
    useChatStore.setState((s) => ({ reasoning: { ...s.reasoning, expanded: true } }))
    store.appendDelta('回答')
    expect(useChatStore.getState().reasoning.expanded).toBe(false)

    useChatStore.setState((s) => ({ reasoning: { ...s.reasoning, expanded: true } }))
    store.toggleReasoning()
    expect(useChatStore.getState().reasoning).toMatchObject({ expanded: false, toggled: true })
    useChatStore.setState((s) => ({ reasoning: { ...s.reasoning, expanded: true } }))
    store.appendDelta('更多回答')
    expect(useChatStore.getState().reasoning.expanded).toBe(true)
  })
})

describe('createChatStore：实例隔离', () => {
  it('两个实例的本地负 id 各自独立递增', () => {
    const storeA = createChatStore()
    const storeB = createChatStore()
    storeA.getState().setSession('sa', [])
    storeB.getState().setSession('sb', [])

    storeA.getState().beginTurn('a1')
    storeA.getState().beginTurn('a2')
    storeB.getState().beginTurn('b1')

    expect(storeA.getState().history.map((message) => message.id)).toEqual([-1, -2])
    expect(storeB.getState().history.map((message) => message.id)).toEqual([-1])
    expect(storeA.getState().sessionId).toBe('sa')
    expect(storeB.getState().sessionId).toBe('sb')
  })

  it('stop 只中止本实例的活动流', async () => {
    const storeA = createChatStore()
    const storeB = createChatStore()
    storeA.getState().setSession('sa', [])
    storeB.getState().setSession('sb', [])

    const streamA = holdStream()
    const pendingA = storeA.getState().send('a')
    const streamB = holdStream()
    const pendingB = storeB.getState().send('b')

    storeB.getState().stop()

    // 未拿到 turn_id 前停止只记意图：服务端回合仍在跑，abort 本地流会留下占锁的孤儿回合。
    expect(streamB.ctl.signal?.aborted).toBe(false)
    expect(streamA.ctl.signal?.aborted).toBe(false)

    streamA.ctl.onEnd?.('aborted')
    streamB.ctl.onEnd?.('aborted')
    streamA.release()
    streamB.release()
    await Promise.all([pendingA, pendingB])
  })

  it('setSession 切会话时中止旧流并重置状态', async () => {
    const store = createChatStore()
    store.getState().setSession('s1', [])
    const { ctl, release } = holdStream()
    const pending = store.getState().send('hi')

    store.getState().setSession('s2', [])

    expect(ctl.signal?.aborted).toBe(true)
    expect(store.getState().busy).toBe(false)
    expect(store.getState().sessionId).toBe('s2')

    ctl.onEnd?.('aborted')
    release()
    await pending
  })

  it('clearSession 中止旧流并完整清空活动会话', async () => {
    const store = createChatStore()
    store.getState().setSession('s1', [assistant()])
    store.getState().setScriptCard({
      message_id: 7,
      script: 'x <- 1',
      analysis_type: null,
      params: {},
      method_context: null,
      user_request: '跑分析',
      status: 'pending',
    })
    const { ctl, release } = holdStream()
    const pending = store.getState().send('hi')

    store.getState().clearSession()

    expect(ctl.signal?.aborted).toBe(true)
    expect(store.getState()).toMatchObject({
      sessionId: null,
      history: [],
      busy: false,
      scriptCard: null,
      dataCard: null,
    })

    ctl.onEnd?.('aborted')
    release()
    await pending
  })

  it('切会话后旧流迟到事件与收尾不污染新会话', async () => {
    const store = createChatStore()
    store.getState().setSession('s1', [])
    const { ctl, release } = holdStream()
    const pending = store.getState().send('old')

    store.getState().setSession('s2', [])
    store.getState().beginTurn('new')

    ctl.onEvent?.({ type: 'delta', text: '旧草稿' })
    ctl.onEvent?.({ type: 'done', message_id: 9, message: assistant({ id: 9 }) })
    ctl.onEnd?.('aborted')

    const s = store.getState()
    expect(s.busy).toBe(true)
    expect(s.draft).toBe('')
    expect(s.history).toHaveLength(1)
    expect(s.history[0].content).toBe('new')

    release()
    await pending
  })

  it('切会话后旧流拒绝不写新会话错误提示', async () => {
    const store = createChatStore()
    let rejectStream: (err: unknown) => void = () => {}
    vi.mocked(streamChat).mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectStream = reject
        }),
    )
    store.getState().setSession('s1', [])
    const pending = store.getState().send('old')

    store.getState().setSession('s2', [])
    store.getState().beginTurn('new')
    rejectStream(new ApiError(500, '旧流失败'))
    await pending

    const s = store.getState()
    expect(s.busy).toBe(true)
    expect(s.notice).toBeNull()
  })
})

describe('finalizeTurn', () => {
  it('done 消息落 history 并清空草稿', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.appendDelta('部分文本')

    store.finalizeTurn(assistant({ id: 7, content: '完整回答' }))

    const s = useChatStore.getState()
    expect(s.draft).toBe('')
    expect(s.history.at(-1)).toMatchObject({ id: 7, content: '完整回答' })
  })

  it('done 消息无图表时带回流式 chart 事件累积的图表', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushChart({ type: 'image', image_b64: 'eHl6' })

    store.finalizeTurn(assistant({ results: { charts: [] } }))

    expect(useChatStore.getState().history.at(-1)?.results?.charts).toEqual([
      { type: 'image', image_b64: 'eHl6' },
    ])
  })

  it('done 消息自带图表时优先用消息里的（不重复）', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushChart({ type: 'image', image_b64: '旧的' })

    store.finalizeTurn(
      assistant({
        results: { charts: [{ type: 'image', image_b64: '新的' }] },
      }),
    )

    expect(useChatStore.getState().history.at(-1)?.results?.charts).toEqual([
      { type: 'image', image_b64: '新的' },
    ])
  })
})

describe('卡片状态', () => {
  const scriptCard: ScriptCardPayload = {
    message_id: 3,
    script: 'DESeq2 代码',
    analysis_type: 'bulk_de',
    params: {},
    method_context: null,
    user_request: '跑差异表达',
    status: 'pending',
  }

  const dataCard: DataCardPayload = {
    message_id: 4,
    query: '肝癌',
    message: '找到 2 个候选',
    candidates: [
      {
        source: 'geo',
        asset_id: 'GSE1',
        title: 'HCC RNA-seq',
        asset_type: 'dataset',
        reason: '匹配关键词',
        description: '',
        metadata: {},
      },
    ],
  }

  it('脚本卡片在 done 收尾后仍保留（done.message 不含卡片状态）', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.setScriptCard(scriptCard)

    store.finalizeTurn(assistant())
    store.endTurn('done')

    expect(useChatStore.getState().scriptCard).toEqual(scriptCard)
  })

  it('数据候选卡片在收尾后仍保留，下一轮 beginTurn 才清空', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.setDataCard(dataCard)
    store.finalizeTurn(assistant())
    store.endTurn('done')

    expect(useChatStore.getState().dataCard).toEqual(dataCard)

    useChatStore.getState().beginTurn('下一轮')
    expect(useChatStore.getState().dataCard).toBeNull()
    expect(useChatStore.getState().scriptCard).toBeNull()
    expect(useChatStore.getState().notice).toBeNull()
  })
})

describe('约束1：空内容照常记录', () => {
  it('done 空内容也落 history，不丢弃、不写错误提示', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')

    store.finalizeTurn(assistant({ id: 9, content: '' }))
    store.endTurn('done')

    const s = useChatStore.getState()
    expect(s.history.at(-1)).toMatchObject({ role: 'assistant', content: '' })
    expect(s.notice).toBeNull()
    expect(s.busy).toBe(false)
  })

  it('空内容但有流式图表 → 图表随消息保留（组件层据此抑制兜底）', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushChart({ type: 'image', image_b64: 'eHl6' })

    store.finalizeTurn(assistant({ content: '' }))

    expect(useChatStore.getState().history.at(-1)?.results?.charts).toEqual([
      { type: 'image', image_b64: 'eHl6' },
    ])
  })
})

describe('约束2：收尾唯一通道（动作层）', () => {
  it('tool_status end 不关 busy；endTurn / failTurn 才关', () => {
    const store = useChatStore.getState()
    store.setSession('s1', [])
    store.beginTurn('hi')
    store.pushTool({ name: 'run_analysis', phase: 'end', label: '运行分析' })
    expect(useChatStore.getState().busy).toBe(true)

    useChatStore.getState().endTurn('done')
    expect(useChatStore.getState().busy).toBe(false)

    store.beginTurn('第二轮')
    store.pushTool({ name: 'run_analysis', phase: 'end', label: '运行分析' })
    expect(useChatStore.getState().busy).toBe(true)

    useChatStore.getState().failTurn('boom')
    expect(useChatStore.getState().busy).toBe(false)
  })
})

describe('send：SSE 接线', () => {
  it('tool_status 透传检索结果条数', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')

    ctl.onEvent?.({
      type: 'tool_status',
      name: 'search_knowledge',
      phase: 'end',
      label: '检索文献',
      count: 3,
    })

    expect(useChatStore.getState().tools[0]).toMatchObject({
      name: 'search_knowledge',
      phase: 'end',
      label: '检索文献',
      count: 3,
    })

    ctl.onEnd?.('closed')
    release()
    await pending
  })

  it('约束2（流式层）：tool_status/delta 不关 busy，onEnd 才关', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    expect(useChatStore.getState().busy).toBe(true)

    ctl.onEvent?.({ type: 'tool_status', name: 'run_analysis', phase: 'start', label: '运行分析' })
    ctl.onEvent?.({ type: 'delta', text: '中间文本' })
    ctl.onEvent?.({ type: 'tool_status', name: 'run_analysis', phase: 'end', label: '运行分析' })
    expect(useChatStore.getState().busy).toBe(true)

    ctl.onEnd?.('closed')
    expect(useChatStore.getState().busy).toBe(false)
    expect(useChatStore.getState().history.at(-1)).toMatchObject({
      role: 'assistant',
      content: '中间文本',
    })
    expect(useChatStore.getState().notice).toEqual({
      kind: 'error',
      text: '连接中断，回答可能不完整。',
    })

    release()
    await pending
  })

  it('提前 EOF 且无部分内容时提示连接结束，而不是静默清空', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')

    ctl.onEnd?.('closed')
    expect(useChatStore.getState().busy).toBe(false)
    expect(useChatStore.getState().history).toMatchObject([{ role: 'user', content: 'hi' }])
    expect(useChatStore.getState().notice).toEqual({
      kind: 'error',
      text: '连接提前结束，未收到回答，请重试。',
    })

    release()
    await pending
  })

  it('happy path：delta→draft、done→history、onEnd(done) 收尾', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('跑差异表达')

    expect(streamChat).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: 's1', prompt: '跑差异表达' }),
    )

    expect(vi.mocked(streamChat).mock.calls[0][0]).not.toHaveProperty('mode')

    ctl.onEvent?.({ type: 'delta', text: '正在' })
    ctl.onEvent?.({ type: 'delta', text: '处理' })
    expect(useChatStore.getState().draft).toBe('正在处理')

    ctl.onEvent?.({
      type: 'done',
      message_id: 7,
      message: assistant({ id: 7, content: '完整回答' }),
    })
    expect(useChatStore.getState().history.at(-1)).toMatchObject({
      role: 'assistant',
      content: '完整回答',
    })

    ctl.onEnd?.('done')
    release()
    await pending

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.draft).toBe('')
    expect(s.notice).toBeNull()
  })

  it('error 事件 → failTurn 关 busy 并写提示；后续 onEnd(error) 不覆盖', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')

    ctl.onEvent?.({ type: 'error', message: 'LLM 调用失败' })
    expect(useChatStore.getState().busy).toBe(false)
    expect(useChatStore.getState().notice).toEqual({ kind: 'error', text: 'LLM 调用失败' })

    ctl.onEnd?.('error')
    expect(useChatStore.getState().notice).toEqual({ kind: 'error', text: 'LLM 调用失败' })

    release()
    await pending
  })

  it('请求体不再携带模式字段', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('TP53 的功能是什么？')

    expect(streamChat).toHaveBeenCalledWith(
      expect.objectContaining({ prompt: 'TP53 的功能是什么？' }),
    )
    expect(vi.mocked(streamChat).mock.calls.at(-1)?.[0]).not.toHaveProperty('mode')

    ctl.onEnd?.('done')
    release()
    await pending
  })

  it('send 将完整 cluster_context 原样传给 streamChat', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const clusterContext = {
      project_id: 'p1',
      session_id: 's1',
      run_id: 'r1',
      cluster_attempt_id: 'a1',
      marker_attempt_id: 'm1',
      cluster_id: '0',
      review_id: '0123456789abcdef0123456789abcdef',
      version: 'a'.repeat(64),
      recipient: { provider: 'openai', model: 'gpt-x', endpoint: 'b'.repeat(16), endpoint_label: 'api.example.com' },
    }
    const pending = useChatStore.getState().send('解释簇 0', undefined, undefined, true, clusterContext)

    expect(vi.mocked(streamChat).mock.calls.at(-1)?.[0]).toMatchObject({
      discussion: true,
      clusterContext,
    })

    ctl.onEnd?.('done')
    release()
    await pending
  })

  it('cluster_context 预流 409 撤下本次乐观用户项，保留已确认历史', async () => {
    const clusterContext = {
      project_id: 'p1',
      session_id: 's1',
      run_id: 'r1',
      cluster_attempt_id: 'a1',
      marker_attempt_id: 'm1',
      cluster_id: '0',
      review_id: '0123456789abcdef0123456789abcdef',
      version: 'a'.repeat(64),
      recipient: { provider: 'openai', model: 'gpt-x', endpoint: 'b'.repeat(16), endpoint_label: 'api.example.com' },
    }
    useChatStore.getState().setSession('s1', [assistant({ content: '既有回答' })])
    vi.mocked(streamChat).mockImplementationOnce(() =>
      Promise.reject(new ApiError(409, '所选簇资料版本已变化，请重新预览')),
    )

    await useChatStore.getState().send('讨论这个簇', undefined, undefined, true, clusterContext)

    const s = useChatStore.getState()
    expect(s.history.map((message) => message.content)).toEqual(['既有回答'])
    expect(s.lastSubmissionId).toBeNull()
    expect(s.notice?.text).toContain('请重新预览')
  })

  it('HTTP 409 → ApiError detail 落提示（onEnd(error) 未提前收尾时由 catch 兜）', async () => {
    vi.mocked(streamChat).mockImplementationOnce((options) => {
      options.onEnd('error')
      return Promise.reject(new ApiError(409, '该会话已有任务在进行'))
    })
    useChatStore.getState().setSession('s1', [])

    await useChatStore.getState().send('并发提问')

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.notice).toEqual({ kind: 'error', text: '该会话已有任务在进行' })
  })

  it('连接中断后的重试复用同一 submission_id，服务端才能识别为同一轮', async () => {
    const first = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    first.ctl.onEnd?.('closed')
    first.release()
    await pending

    const submissionId = useChatStore.getState().lastSubmissionId
    expect(submissionId).toBeTruthy()

    const second = holdStream()
    const retry = useChatStore.getState().send('hi', undefined, submissionId ?? undefined)
    expect(vi.mocked(streamChat).mock.calls.at(-1)?.[0].submissionId).toBe(submissionId)
    second.ctl.onEnd?.('done')
    second.release()
    await retry
  })

  it('error 事件后清空 submission_id，重试按新回合提交', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    ctl.onEvent?.({ type: 'error', message: 'LLM 调用失败' })
    expect(useChatStore.getState().lastSubmissionId).toBeNull()
    release()
    await pending
  })

  it('重试复用提交身份时不再追加重复的用户消息', async () => {
    const first = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    first.ctl.onTurnId?.('turn-7')
    first.ctl.onEnd?.('closed')
    first.release()
    await pending

    const before = useChatStore.getState().history.filter((m) => m.role === 'user').length
    const submissionId = useChatStore.getState().lastSubmissionId ?? undefined
    const retry = holdStream()
    const again = useChatStore.getState().send('hi', undefined, submissionId)

    expect(useChatStore.getState().history.filter((m) => m.role === 'user')).toHaveLength(before)
    retry.ctl.onEnd?.('done')
    retry.release()
    await again
  })

  it('断线后用重试回放同一提交，done 会替换半截回答而不是再追加', async () => {
    const first = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    const options = vi.mocked(streamChat).mock.calls[0][0]
    options.onTurnId?.('turn-8')
    options.onEvent({ type: 'delta', text: '半截', cursor: 1 })
    vi.mocked(resumeTurn).mockImplementation(async (resumeOptions) =>
      resumeOptions.onEnd('closed'),
    )
    options.onEnd?.('closed')
    first.release()
    await pending
    expect(useChatStore.getState().history.at(-1)).toMatchObject({ content: '半截' })

    const submissionId = useChatStore.getState().lastSubmissionId ?? undefined
    const retry = holdStream()
    const again = useChatStore.getState().send('hi', undefined, submissionId)
    retry.ctl.onEvent?.({
      type: 'done',
      cursor: 2,
      message_id: 9,
      message: assistant({ id: 9, content: '半截补齐' }),
    })
    retry.ctl.onEnd?.('done')
    retry.release()
    await again

    const assistants = useChatStore.getState().history.filter((m) => m.role === 'assistant')
    expect(assistants).toHaveLength(1)
    expect(assistants[0]).toMatchObject({ id: 9, content: '半截补齐' })
  })

  it('出错留下的半截回答，用原提交身份重试成功后同样被替换', async () => {
    useChatStore.getState().setSession('s1', [])
    useChatStore.getState().beginTurn('hi')
    useChatStore.getState().appendDelta('半截')
    useChatStore.setState({ lastSubmissionId: 'sub-1' })
    useChatStore.getState().failTurn('上游超时')

    const retry = holdStream()
    const again = useChatStore.getState().send('hi', undefined, 'sub-1')
    retry.ctl.onEvent?.({
      type: 'done',
      cursor: 1,
      message_id: 10,
      message: assistant({ id: 10, content: '完整回答' }),
    })
    retry.ctl.onEnd?.('done')
    retry.release()
    await again

    const assistants = useChatStore.getState().history.filter((m) => m.role === 'assistant')
    expect(assistants).toHaveLength(1)
    expect(assistants[0]).toMatchObject({ id: 10, content: '完整回答' })
  })

  it('收到回合身份后写入挂起记录，done 时清除', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    const options = vi.mocked(streamChat).mock.calls[0][0]

    options.onTurnId?.('turn-1')
    options.onEvent({ type: 'delta', text: '答', cursor: 1 })
    expect(readPendingTurn('s1')).toMatchObject({
      turnId: 'turn-1',
      cursor: 1,
      submissionId: options.submissionId,
    })

    ctl.onEvent?.({ type: 'done', message_id: 3, message: assistant({ id: 3 }) })
    ctl.onEnd?.('done')
    release()
    await pending

    expect(readPendingTurn('s1')).toBeNull()
  })

  it('连接中断保留挂起记录，供刷新后续接', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    const options = vi.mocked(streamChat).mock.calls[0][0]

    options.onTurnId?.('turn-2')
    options.onEvent({ type: 'delta', text: '半截', cursor: 4 })
    ctl.onEnd?.('closed')
    release()
    await pending

    expect(readPendingTurn('s1')).toMatchObject({ turnId: 'turn-2', cursor: 4 })
  })

  it('短暂断线后自动按游标续订一次，收到 done 正常收尾', async () => {
    const { ctl, release } = holdStream()
    const held: { onEvent?: (event: SseEvent) => void; onEnd?: (reason: EndReason) => void } = {}
    let releaseResume = () => {}
    const resumeGate = new Promise<void>((resolve) => {
      releaseResume = () => resolve(undefined)
    })
    vi.mocked(resumeTurn).mockImplementationOnce((options) => {
      held.onEvent = options.onEvent
      held.onEnd = options.onEnd
      return resumeGate
    })
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    const options = vi.mocked(streamChat).mock.calls[0][0]

    options.onTurnId?.('turn-9')
    options.onEvent({ type: 'delta', text: '半截', cursor: 2 })
    ctl.onEnd?.('closed')
    release()
    await vi.waitFor(() => expect(resumeTurn).toHaveBeenCalled())

    expect(vi.mocked(resumeTurn).mock.calls[0][0]).toMatchObject({ turnId: 'turn-9', after: 2 })
    expect(useChatStore.getState().busy).toBe(true)

    held.onEvent?.({ type: 'delta', text: '补齐', cursor: 3 })
    held.onEvent?.({
      type: 'done',
      cursor: 4,
      message_id: 5,
      message: assistant({ id: 5, content: '半截补齐' }),
    })
    held.onEnd?.('done')
    releaseResume()
    await pending

    expect(useChatStore.getState().busy).toBe(false)
    expect(useChatStore.getState().history.at(-1)).toMatchObject({ id: 5 })
    expect(readPendingTurn('s1')).toBeNull()
  })

  it('断线留下的半截回答在续接 done 时被定稿消息替换，不留重复', async () => {
    const { ctl, release } = holdStream()
    // 首次续订两次都断线：走 endTurn('closed')，半截回答落成本地消息。
    vi.mocked(resumeTurn).mockImplementation(async (options) => options.onEnd('closed'))
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    const options = vi.mocked(streamChat).mock.calls[0][0]

    options.onTurnId?.('turn-11')
    options.onEvent({ type: 'delta', text: '半截', cursor: 2 })
    ctl.onEnd?.('closed')
    release()
    await pending

    expect(useChatStore.getState().history.at(-1)).toMatchObject({ content: '半截' })
    expect(readPendingTurn('s1')).toMatchObject({ turnId: 'turn-11', cursor: 2 })

    // 再次续接成功：定稿消息应替换那条半截回答，而不是追加。
    const held: { onEvent?: (event: SseEvent) => void; onEnd?: (reason: EndReason) => void } = {}
    let releaseResume = () => {}
    const resumeGate = new Promise<void>((resolve) => {
      releaseResume = () => resolve(undefined)
    })
    vi.mocked(resumeTurn).mockImplementationOnce((resumeOptions) => {
      held.onEvent = resumeOptions.onEvent
      held.onEnd = resumeOptions.onEnd
      return resumeGate
    })
    const resumed = useChatStore.getState().resume()
    held.onEvent?.({
      type: 'done',
      cursor: 3,
      message_id: 6,
      message: assistant({ id: 6, content: '半截补齐' }),
    })
    held.onEnd?.('done')
    releaseResume()
    await resumed

    const assistants = useChatStore.getState().history.filter((m) => m.role === 'assistant')
    expect(assistants).toHaveLength(1)
    expect(assistants[0]).toMatchObject({ id: 6, content: '半截补齐' })
    expect(useChatStore.getState().notice).toBeNull()
  })

  it('stop 请求服务端停止而不是断开本地流', async () => {
    const { ctl, release } = holdStream()
    vi.mocked(stopTurn).mockResolvedValue(undefined)
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')
    vi.mocked(streamChat).mock.calls[0][0].onTurnId?.('turn-3')

    useChatStore.getState().stop()

    expect(stopTurn).toHaveBeenCalledWith('s1', 'turn-3')
    expect(ctl.signal?.aborted).toBe(false)
    expect(useChatStore.getState().busy).toBe(true)

    ctl.onEnd?.('done')
    release()
    await pending
  })

  it('resume 按挂起游标续接，已完成回合不重复追加助手消息', async () => {
    writePendingTurn('s1', { turnId: 'turn-4', cursor: 2 })
    const held: {
      onEvent?: (event: SseEvent) => void
      onEnd?: (reason: EndReason) => void
    } = {}
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = () => resolve(undefined)
    })
    vi.mocked(resumeTurn).mockImplementationOnce((options) => {
      held.onEvent = options.onEvent
      held.onEnd = options.onEnd
      return gate
    })
    useChatStore.getState().setSession('s1', [assistant({ id: 8, content: '已保存回答' })])

    const pending = useChatStore.getState().resume()
    expect(resumeTurn).toHaveBeenCalledWith(
      expect.objectContaining({ turnId: 'turn-4', after: 2 }),
    )
    expect(useChatStore.getState().busy).toBe(true)

    held.onEvent?.({
      type: 'done',
      cursor: 3,
      message_id: 8,
      message: assistant({ id: 8, content: '已保存回答' }),
    })
    held.onEnd?.('done')
    release()
    await pending

    const s = useChatStore.getState()
    expect(s.busy).toBe(false)
    expect(s.history.filter((m) => m.id === 8)).toHaveLength(1)
    expect(readPendingTurn('s1')).toBeNull()
  })

  it('resume 遇到 410 清空挂起记录并提示', async () => {
    writePendingTurn('s1', { turnId: 'gone', cursor: 1 })
    vi.mocked(resumeTurn).mockImplementationOnce(async (options) => {
      options.onEnd('error')
      throw new ApiError(410, '回合已不可恢复')
    })
    useChatStore.getState().setSession('s1', [])

    await useChatStore.getState().resume()

    expect(readPendingTurn('s1')).toBeNull()
    expect(useChatStore.getState().notice).toEqual({
      kind: 'error',
      text: '回合已不可恢复，已按已保存的对话显示。',
    })
    expect(useChatStore.getState().busy).toBe(false)
  })

  it('stop() 在拿到 turn_id 前记下意图，身份到达后请求服务端停止', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')

    useChatStore.getState().stop()
    expect(ctl.signal?.aborted).toBe(false)
    expect(vi.mocked(stopTurn)).not.toHaveBeenCalled()
    expect(useChatStore.getState().busy).toBe(true)

    ctl.onTurnId?.('turn-1')
    await Promise.resolve()
    expect(vi.mocked(stopTurn)).toHaveBeenCalledWith('s1', 'turn-1')

    ctl.onEnd?.('done')
    expect(useChatStore.getState().busy).toBe(false)

    release()
    await pending
  })

  it('分发接线：compressed→softWarn、chart→figure_json、confirm_card→脚本卡片', async () => {
    const scriptCard: ScriptCardPayload = {
      message_id: 3,
      script: 'DESeq2 代码',
      analysis_type: 'bulk_de',
      params: {},
      method_context: null,
      user_request: '跑差异表达',
      status: 'pending',
    }
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('跑差异表达')

    ctl.onEvent?.({ type: 'compressed', soft_warn: true })
    expect(useChatStore.getState().softWarn).toBe(true)

    ctl.onEvent?.({ type: 'chart', plotly_json: '{"data":[]}' })
    ctl.onEvent?.({ type: 'confirm_card', kind: 'script', payload: scriptCard })
    expect(useChatStore.getState().scriptCard).toEqual(scriptCard)

    ctl.onEvent?.({ type: 'done', message_id: 3, message: assistant({ results: { charts: [] } }) })
    expect(useChatStore.getState().history.at(-1)?.results?.charts).toEqual([
      { type: 'plotly', figure_json: '{"data":[]}' },
    ])

    ctl.onEnd?.('done')
    release()
    await pending
    expect(useChatStore.getState().softWarn).toBe(true)
  })

  it('softWarn 会话级：beginTurn 保留，setSession 复位', async () => {
    const { ctl, release } = holdStream()
    useChatStore.getState().setSession('s1', [])
    const pending = useChatStore.getState().send('hi')

    ctl.onEvent?.({ type: 'compressed', soft_warn: true })
    ctl.onEnd?.('done')
    release()
    await pending
    expect(useChatStore.getState().softWarn).toBe(true)

    useChatStore.getState().beginTurn('下一轮')
    expect(useChatStore.getState().softWarn).toBe(true)

    useChatStore.getState().setSession('s2', [])
    expect(useChatStore.getState().softWarn).toBe(false)
  })
})
