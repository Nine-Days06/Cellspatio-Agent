/** 对话状态 store：草稿流式、消息历史、过程条、确认卡片与 SSE 接线。

两条硬约束（见计划 T5）：
- 约束 1：done 消息 content 可能为空字符串（知识库不可用时），照常落 history，不丢弃、不报错。
- 约束 2：busy 只能由 endTurn / failTurn 关闭；tool_status / delta / chart
  等中间事件绝不关闭 busy（后端不保证发 tool_status end，见 agent_runtime）。
*/
import { create } from 'zustand'
import { ApiError } from '@/lib/http'
import { resumeTurn, stopTurn, streamChat, type EndReason, type SseEvent } from '@/lib/sse'
import { clearPendingTurn, readPendingTurn, writePendingTurn } from '@/lib/turnResume'
import {
  chartFromEvent,
  type ChartItem,
  type ClusterContextSelection,
  type DataCardPayload,
  type ResearchContextSelection,
  type ScriptCardPayload,
  type WireMessage,
} from '@/lib/types'

export type NoticeKind = 'info' | 'error'

export interface ChatNotice {
  kind: NoticeKind
  text: string
  code?: 'cluster-context-rejected'
}

/** turn 收尾原因；error 不走 endTurn（由 error 事件 / catch 的 failTurn 处理）。 */
export type TurnEndReason = 'done' | 'aborted' | 'closed'

/** 后端 tool_status 事件的一条记录；仅用于过程展示，绝不参与 busy 收尾（约束 2）。 */
export interface ToolStatusEntry {
  name: string
  phase: 'start' | 'end'
  label?: string
  /** 检索类工具结束时的结果条数；仅用于展示事实，不代表成功/完成。 */
  count?: number
  at?: number
}

/** 思考条最多保留的字符数；超出后停止追加并就地提示已截断。 */
export const REASONING_CHAR_LIMIT = 20000

/** 本轮思考的界面状态；只用于展示，不进入正文、历史或持久化。 */
export interface ReasoningState {
  text: string
  /** 当前连续思考段的开始时间；null 表示此刻不在输出思考。 */
  startedAt: number | null
  /** 已完成思考段的累计毫秒，不含工具等待时间。 */
  elapsedMs: number
  /** 最终挂靠的助手消息 id；done 或本地 partial 落库时写入。 */
  messageId: number | null
  truncated: boolean
  expanded: boolean
  /** 用户手动展开/收起过；此后本轮不再自动改变展开状态。 */
  toggled: boolean
}

/** 清空本轮思考；新会话、新轮次和失败收尾共用。 */
export const emptyReasoning = (): ReasoningState => ({
  text: '',
  startedAt: null,
  elapsedMs: 0,
  messageId: null,
  truncated: false,
  expanded: false,
  toggled: false,
})

/** 结束当前思考段并累计耗时；不在思考中则原样返回。 */
function pauseReasoning(state: ReasoningState, at: number): ReasoningState {
  if (state.startedAt === null) return state
  return {
    ...state,
    startedAt: null,
    elapsedMs: state.elapsedMs + Math.max(0, at - state.startedAt),
  }
}

interface ChatState {
  sessionId: string | null
  history: WireMessage[]
  draft: string
  reasoning: ReasoningState
  /** 流式进行中；只能被 endTurn / failTurn 关闭（约束 2） */
  busy: boolean
  tools: ToolStatusEntry[]
  notice: ChatNotice | null
  /** 本轮 chart 事件累积，done.message 无图表时兜底 */
  charts: ChartItem[]
  scriptCard: ScriptCardPayload | null
  dataCard: DataCardPayload | null
  /** 会话级：上下文接近压缩阈值；beginTurn 保留，setSession 复位 */
  softWarn: boolean
  setSession: (sessionId: string, history: WireMessage[]) => void
  /** 删除最后一个会话：中止活动流并完整清空，保留 null 表示无活动会话。 */
  clearSession: () => void
  /** 开始一轮：默认把用户消息追加到 history；重试回放时传 false 避免重复。 */
  beginTurn: (prompt: string, append?: boolean) => void
  appendDelta: (text: string) => void
  appendReasoning: (text: string) => void
  toggleReasoning: () => void
  pushTool: (entry: ToolStatusEntry) => void
  pushChart: (item: ChartItem) => void
  setScriptCard: (payload: ScriptCardPayload | null) => void
  setDataCard: (payload: DataCardPayload | null) => void
  setNotice: (notice: ChatNotice | null) => void
  /** done 事件：把助手消息落进 history（约束 1：空内容照常记录） */
  finalizeTurn: (message: WireMessage) => void
  /** 非 SSE 的成功结果（如确认执行返回的助手消息）直接追加到 history */
  appendMessage: (message: WireMessage) => void
  /** done / aborted / closed 的幂等收尾：关 busy、清过程条；error 不走这里 */
  endTurn: (reason: TurnEndReason) => void
  /** error 收尾：关 busy + 写错误提示；busy 已关时幂等（不覆盖已有提示） */
  failTurn: (message: string) => void
  /** 发起一轮对话：beginTurn → streamChat 接线；busy 或无会话时直接返回 */
  send: (
    prompt: string,
    researchContext?: ResearchContextSelection,
    submissionId?: string,
    discussion?: boolean,
    clusterContext?: ClusterContextSelection,
  ) => Promise<void>
  /** 上一次提交身份；重试沿用它，服务端据此识别为同一回合 */
  lastSubmissionId: string | null
  /** 回合不可续接时递增；页面据此重取已保存消息 */
  resyncAt: number
  /** 中止当前流：只 abort 信号，busy 等 onEnd(aborted) 收尾才关 */
  stop: () => void
  /** 刷新/断线后按 sessionStorage 里的游标续接同一回合；无挂起回合时直接返回 */
  resume: () => Promise<void>
}

export function createChatStore() {
  /** 本地 user 消息用负 id/seq，与服务端正 id 区分。 */
  let localSeq = 0
  /** 当前进行中的流；stop() 通过它 abort。 */
  let activeStream: AbortController | null = null
  /** 当前回合身份与已收到的最大游标；未收到响应头前为 null。 */
  let activeTurn: { turnId: string; cursor: number; submissionId?: string } | null = null
  /** 响应头尚未返回时用户已点停止；拿到 turn_id 后补发服务端停止。 */
  let pendingStop = false
  /** 断线收尾时落进历史的本地半截回答；续接到 done 时用定稿消息替换它。 */
  let activePartialId: number | null = null

  return create<ChatState>((set, get) => {
    const resetSession = (sessionId: string | null, history: WireMessage[]): void => {
      activeStream?.abort()
      activeStream = null
      activeTurn = null
      pendingStop = false
      activePartialId = null
      set({
        sessionId,
        history,
        draft: '',
        reasoning: emptyReasoning(),
        busy: false,
        tools: [],
        notice: null,
        charts: [],
        scriptCard: null,
        dataCard: null,
        softWarn: false,
        lastSubmissionId: null,
        resyncAt: 0,
      })
    }

    /** SSE 事件分发：只推进状态；唯一允许关 busy 的分支是 error → failTurn（约束 2）。 */
    const dispatch = (event: SseEvent): void => {
      switch (event.type) {
        case 'delta':
          if (typeof event.text === 'string') {
            if (event.source === 'reasoning') get().appendReasoning(event.text)
            else get().appendDelta(event.text)
          }
          break
        case 'tool_status': {
          const phase = event.phase
          if (typeof event.name !== 'string' || (phase !== 'start' && phase !== 'end')) break
          get().pushTool({
            name: event.name,
            phase,
            label: typeof event.label === 'string' ? event.label : undefined,
            count: typeof event.count === 'number' ? event.count : undefined,
          })
          break
        }
        case 'confirm_card':
          if (event.kind === 'script' && event.payload) {
            get().setScriptCard(event.payload as ScriptCardPayload)
          } else if (event.kind === 'data' && event.payload) {
            get().setDataCard(event.payload as DataCardPayload)
          }
          break
        case 'chart': {
          const plotly = typeof event.plotly_json === 'string' ? event.plotly_json : undefined
          const image = typeof event.image_b64 === 'string' ? event.image_b64 : undefined
          if (plotly !== undefined || image !== undefined) {
            get().pushChart(
              chartFromEvent({ type: 'chart', plotly_json: plotly, image_b64: image }),
            )
          }
          break
        }
        case 'compressed':
          if (typeof event.soft_warn === 'boolean') set({ softWarn: event.soft_warn })
          break
        case 'done':
          if (event.message) get().finalizeTurn(event.message as WireMessage)
          break
        case 'error':
          // 服务端已定稿该回合：重试必须是新提交，不能回放旧错误。
          set({ lastSubmissionId: null })
          get().failTurn(
            typeof event.message === 'string' && event.message ? event.message : '对话发生错误',
          )
          break
        default:
          break
      }
    }

    /** 用当前 activeTurn 续订事件流；短暂断线重试一次，其余收尾/410/错误在此落状态。 */
    const followActive = async (sessionId: string, controller: AbortController): Promise<void> => {
      const isCurrent = (): boolean => activeStream === controller
      const turnId = activeTurn?.turnId
      if (!turnId) return
      for (let attempt = 0; attempt < 2; attempt += 1) {
        let reason: EndReason | null = null
        try {
          await resumeTurn({
            turnId,
            after: activeTurn?.cursor ?? 0,
            signal: controller.signal,
            onEvent: (event) => {
              if (!isCurrent()) return
              if (typeof event.cursor === 'number' && activeTurn) {
                activeTurn.cursor = Math.max(activeTurn.cursor, event.cursor)
                writePendingTurn(sessionId, activeTurn)
              }
              dispatch(event)
            },
            onEnd: (end) => {
              if (!isCurrent()) return
              reason = end
              if (end === 'closed') return
              clearPendingTurn(sessionId)
              if (end !== 'error') get().endTurn(end)
            },
          })
        } catch (err) {
          if (!isCurrent()) return
          if (err instanceof ApiError && (err.status === 410 || err.status === 404)) {
            clearPendingTurn(sessionId)
            activeTurn = null
            set({ lastSubmissionId: null })
            set({ resyncAt: Date.now() })
            get().failTurn('回合已不可恢复，已按已保存的对话显示。')
            return
          }
          if (reason === 'closed') continue
          const text = err instanceof Error ? err.message : String(err)
          if (get().busy) get().failTurn(text)
          else get().setNotice({ kind: 'error', text })
          return
        }
        if (reason !== null && reason !== 'closed') return
      }
      // 续订仍断开：保留挂起记录与已生成内容；刷新后从服务端历史重建。
      if (isCurrent() && get().busy) get().endTurn('closed')
    }

    return {
      sessionId: null,
      history: [],
      draft: '',
      reasoning: emptyReasoning(),
      busy: false,
      tools: [],
      notice: null,
      charts: [],
      scriptCard: null,
      dataCard: null,
      softWarn: false,
      lastSubmissionId: null,
      resyncAt: 0,

      setSession(sessionId, history) {
        resetSession(sessionId, history)
      },

      clearSession() {
        resetSession(null, [])
      },

      beginTurn(prompt, append = true) {
        localSeq += 1
        const user: WireMessage = {
          id: -localSeq,
          session_id: get().sessionId ?? '',
          seq: -localSeq,
          role: 'user',
          content: prompt,
          timestamp: new Date().toISOString(),
          results: null,
          pending_script: null,
        }
        set((state) => ({
          history: append ? [...state.history, user] : state.history,
          draft: '',
          reasoning: emptyReasoning(),
          busy: true,
          tools: [],
          notice: null,
          charts: [],
          scriptCard: null,
          dataCard: null,
          // softWarn 是会话级状态，本轮保留
        }))
      },

      appendDelta(text) {
        set((state) => {
          const paused = pauseReasoning(state.reasoning, Date.now())
          const reasoning =
            paused.toggled || !paused.expanded ? paused : { ...paused, expanded: false }
          return {
            draft: state.draft + text,
            // 正式回答开始输出：结束当前思考段；未手动操作过时同时收起。
            ...(reasoning !== state.reasoning ? { reasoning } : {}),
          }
        })
      },

      appendReasoning(text) {
        if (!text) return
        set((state) => {
          const current = state.reasoning
          const room = REASONING_CHAR_LIMIT - current.text.length
          if (room <= 0) {
            return current.truncated
              ? state
              : { reasoning: { ...current, truncated: true } }
          }
          return {
            reasoning: {
              ...current,
              text: current.text + text.slice(0, room),
              // 工具调用后的新一轮思考：新开一个计时段，仍在同一轮内拼接。
              startedAt: current.startedAt ?? Date.now(),
              truncated: current.truncated || text.length > room,
            },
          }
        })
      },

      toggleReasoning() {
        set((state) => ({
          reasoning: {
            ...state.reasoning,
            expanded: !state.reasoning.expanded,
            toggled: true,
          },
        }))
      },

      pushTool(entry) {
        set((state) => {
          // 同一阶段结束后迟到的 start 不能让它重新出现
          const existing = state.tools.find((tool) => tool.name === entry.name)
          if (entry.phase === 'start' && existing?.phase === 'end') return state
          const next = { tools: [...state.tools.filter((t) => t.name !== entry.name), entry] }
          if (entry.phase === 'start' && state.reasoning.startedAt !== null) {
            return { ...next, reasoning: pauseReasoning(state.reasoning, Date.now()) }
          }
          // 同名工具只留最新一条（start → end 覆盖）
          return next
        })
      },

      pushChart(item) {
        set((state) => ({ charts: [...state.charts, item] }))
      },

      setScriptCard(payload) {
        set({ scriptCard: payload })
      },

      setDataCard(payload) {
        set({ dataCard: payload })
      },

      setNotice(notice) {
        set({ notice })
      },

      finalizeTurn(message) {
        const partialId = activePartialId
        activePartialId = null
        set((state) => {
          const hasCharts = (message.results?.charts?.length ?? 0) > 0
          const results = hasCharts ? message.results : { ...message.results, charts: state.charts }
          const reasoning = pauseReasoning(state.reasoning, Date.now())
          const hasReasoning = reasoning.text.length > 0
          if (partialId !== null) {
            const index = state.history.findIndex((item) => item.id === partialId)
            if (index >= 0) {
              const history = [...state.history]
              history[index] = { ...message, results }
              return {
                history,
                draft: '',
                reasoning: hasReasoning ? { ...reasoning, messageId: message.id } : reasoning,
              }
            }
          }
          // 续接已完成回合时历史里可能已有这条助手消息，不能再追加一次。
          const known = state.history.some((item) => item.id === message.id)
          return {
            history: known ? state.history : [...state.history, { ...message, results }],
            draft: '',
            reasoning: hasReasoning ? { ...reasoning, messageId: message.id } : reasoning,
          }
        })
      },

      appendMessage(message) {
        set((state) => ({ history: [...state.history, message] }))
      },

      endTurn(reason) {
        if (!get().busy) return // 幂等：重复收尾不改状态
        const state = get()
        // 回合已定稿：之后的重试是新提交，不该回放旧回合。
        if (reason === 'done') set({ lastSubmissionId: null })
        const hasReasoning = state.reasoning.text.length > 0
        if (reason === 'done') {
          set({
            busy: false,
            tools: [],
            draft: '',
            notice: null,
            reasoning: pauseReasoning(state.reasoning, Date.now()),
          })
          return
        }
        if (!state.draft.trim() && !hasReasoning) {
          set({
            busy: false,
            tools: [],
            draft: '',
            reasoning: emptyReasoning(),
            ...(reason === 'closed'
              ? { notice: { kind: 'error' as const, text: '连接提前结束，未收到回答，请重试。' } }
              : {}),
          })
          return
        }
        // 停止/断线时保留已生成内容，避免部分回答静默消失。
        localSeq += 1
        const partial: WireMessage = {
          id: -localSeq,
          session_id: state.sessionId ?? '',
          seq: -localSeq,
          role: 'assistant',
          content: state.draft,
          timestamp: new Date().toISOString(),
          results: state.charts.length > 0 ? { charts: state.charts } : null,
          pending_script: null,
        }
        set({
          busy: false,
          tools: [],
          draft: '',
          history: [...state.history, partial],
          notice:
            reason === 'aborted'
              ? {
                  kind: 'info',
                  text: state.draft.trim()
                    ? '已停止，保留已生成的部分回答。'
                    : '已停止，已保留本次思考。',
                }
              : {
                  kind: 'error',
                  text: state.draft.trim()
                    ? '连接中断，回答可能不完整。'
                    : '连接中断，已保留本次思考。',
                },
          reasoning: hasReasoning
            ? { ...pauseReasoning(state.reasoning, Date.now()), messageId: partial.id }
            : emptyReasoning(),
        })
        // 只有断线留下的半截会被服务端定稿替换；用户主动停止不再续接。
        if (reason === 'closed') activePartialId = partial.id
      },

      failTurn(message) {
        if (!get().busy) return // 幂等：busy 已关时不覆盖已有提示
        const state = get()
        const notice: ChatNotice = { kind: 'error', text: message }
        if (!state.draft.trim()) {
          // 失败不把上一轮思考留到下一轮；下一轮 beginTurn 也会再清一次。
          set({
            busy: false,
            tools: [],
            draft: '',
            reasoning: emptyReasoning(),
            notice,
          })
          return
        }
        // 出错前已生成的文本不能丢：落成本地 partial 消息，刷新前至少可见。
        localSeq += 1
        const partial: WireMessage = {
          id: -localSeq,
          session_id: state.sessionId ?? '',
          seq: -localSeq,
          role: 'assistant',
          content: state.draft,
          timestamp: new Date().toISOString(),
          results: state.charts.length > 0 ? { charts: state.charts } : null,
          pending_script: null,
        }
        set({
          busy: false,
          tools: [],
          draft: '',
          history: [...state.history, partial],
          reasoning:
            state.reasoning.text.length > 0
              ? { ...pauseReasoning(state.reasoning, Date.now()), messageId: partial.id }
              : emptyReasoning(),
          notice,
        })
        // 传输失败仍可用原提交身份重试，届时 done 要替换这条半截。
        activePartialId = partial.id
      },

      async send(prompt, researchContext, reuseSubmissionId, discussion, clusterContext) {
        const { sessionId, busy } = get()
        if (busy || !sessionId) return

        // 重试回放：用户消息已在 history 里，服务端也不会重复落库。
        const appendedUser = reuseSubmissionId === undefined
        get().beginTurn(prompt, appendedUser)
        const optimisticUserId = appendedUser ? (get().history.at(-1)?.id ?? null) : null
        // 新提交会开启新一轮；回放同一提交则保留断线半截，等 done 原位替换。
        if (reuseSubmissionId === undefined) activePartialId = null
        const controller = new AbortController()
        activeStream = controller
        activeTurn = null
        pendingStop = false
        const submissionId =
          reuseSubmissionId ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
        set({ lastSubmissionId: submissionId })
        // 切会话或已换流后，迟到事件/收尾不得改写新会话状态。
        const isCurrent = (): boolean => activeStream === controller
        // 短暂断线且已有回合身份时，保留 busy 与草稿，稍后按游标自动续订一次。
        let reconnect = false
        const remember = (): void => {
          if (activeTurn) writePendingTurn(sessionId, activeTurn)
        }
        try {
          await streamChat({
            sessionId,
            prompt,
            researchContext,
            clusterContext,
            submissionId,
          ...(discussion ? { discussion } : {}),
            signal: controller.signal,
            onTurnId: (turnId) => {
              if (!isCurrent()) return
              activeTurn = { turnId, cursor: 0, submissionId }
              remember()
              if (pendingStop) void stopTurn(sessionId, turnId).catch(() => undefined)
            },
            onEvent: (event) => {
              if (!isCurrent()) return
              if (typeof event.cursor === 'number' && activeTurn) {
                activeTurn.cursor = Math.max(activeTurn.cursor, event.cursor)
                remember()
              }
              dispatch(event)
            },
            onEnd: (reason) => {
              if (!isCurrent()) return
              if (reason === 'closed' && activeTurn) {
                reconnect = true
                return
              }
              // closed 保留挂起记录，刷新或稍后重连仍可续接。
              if (reason !== 'closed') clearPendingTurn(sessionId)
              // error 的收尾由 error 事件或 catch 完成，这里不覆盖其 notice（约束 2）
              if (reason !== 'error') get().endTurn(reason)
            },
          })
        } catch (err) {
          if (!isCurrent()) return
          if (
            clusterContext &&
            appendedUser &&
            err instanceof ApiError &&
            err.status === 409 &&
            activeTurn === null
          ) {
            // 回合尚未被服务端受理：撤下本次乐观提问，避免把未提交内容留进历史。
            set((state) => ({
              lastSubmissionId: null,
              history:
                optimisticUserId === null
                  ? state.history
                  : state.history.filter((message) => message.id !== optimisticUserId),
            }))
            const text = err instanceof Error ? err.message : String(err)
            get().failTurn(text)
            get().setNotice({ kind: 'error', text, code: 'cluster-context-rejected' })
            return
          }
          if (err instanceof ApiError && (err.status === 410 || err.status === 404)) {
            // 该提交已被淘汰：再重试只会重复 410，按已保存历史重新同步。
            clearPendingTurn(sessionId)
            activeTurn = null
            set({ lastSubmissionId: null, resyncAt: Date.now() })
            get().failTurn('回合已不可恢复；请以已保存的对话为准。')
            return
          }
          // onEnd(closed) 已经标记要续订；这里的抛错只表示连接断了，不再报错。
          if (!reconnect) {
            const text = err instanceof Error ? err.message : String(err)
            if (get().busy) {
              get().failTurn(text)
            } else {
              // busy 已被 error 事件收尾时，直接写提示
              get().setNotice({ kind: 'error', text })
            }
          }
        } finally {
          if (isCurrent()) activeStream = null
        }
        if (reconnect && activeTurn && get().busy) {
          const next = new AbortController()
          activeStream = next
          await followActive(sessionId, next)
          if (activeStream === next) activeStream = null
        }
      },

      stop() {
        const { sessionId } = get()
        const turn = activeTurn
        if (!turn || !sessionId) {
          // 还没拿到 turn_id 就 abort 会让服务端回合继续占锁；记住意图，等身份到了再停。
          if (activeStream) pendingStop = true
          return
        }
        // 显式停止交给服务端：worker 正常收尾落库，随后同一事件流会收到 done。
        void stopTurn(sessionId, turn.turnId).catch((err: unknown) => {
          if (err instanceof ApiError && (err.status === 410 || err.status === 404)) {
            clearPendingTurn(sessionId)
            activeTurn = null
            set({ lastSubmissionId: null })
            set({ resyncAt: Date.now() })
            get().failTurn('回合已不可恢复；请以已保存的对话为准。')
            return
          }
          get().setNotice({
            kind: 'error',
            text: err instanceof Error ? err.message : String(err),
          })
        })
      },

      async resume() {
        const { sessionId, busy } = get()
        if (!sessionId || busy) return
        const pending = readPendingTurn(sessionId)
        if (!pending) return

        activeTurn = { ...pending }
        if (pending.submissionId) set({ lastSubmissionId: pending.submissionId })
        const controller = new AbortController()
        activeStream = controller
        const isCurrent = (): boolean => activeStream === controller
        set({
          busy: true,
          draft: '',
          reasoning: emptyReasoning(),
          tools: [],
          notice: null,
          charts: [],
          scriptCard: null,
          dataCard: null,
        })
        await followActive(sessionId, controller)
        if (isCurrent()) activeStream = null
      },
    }
  })
}

export const useChatStore = createChatStore()
