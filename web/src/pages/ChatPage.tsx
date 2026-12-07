/** 对话主页（T8）：两栏布局 + 本地输入区 + 会话/历史/卡片接线。
 *
 * 职责边界（组件层全部为受控展示组件，副作用只在这里）：
 * - 输入框文本是本地 state（store.draft 是流式输出，二者不可混用）；
 * - 打开页面自动选中首个会话 → useMessages 首拉走 SessionWorkspace.loadMessages
 *   （module 负责「每会话首次成功才带 ?restore=1」，本层不手工拼查询串）；
 * - 历史查询成功后 hydrate 进 store；busy（流式进行中）时跳过，
 *   绝不借 hydrate 关闭 busy（约束 2）；
 * - busy 只由 endTurn / failTurn / onEnd 关闭；停止按钮与 Esc 只置 abort，
 *   文案不承诺瞬时取消（约束 3）。
 */
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, BookOpen, LogOut, Square } from 'lucide-react'
import { APP_VERSION, StatusBar } from '@/components/AppChrome'
import { ComposerModelPicker } from '@/components/ComposerModelPicker'
import { ResearchContextPicker } from '@/components/ResearchContextPicker'
import { SelectedClusterAttachment } from '@/components/SelectedClusterPreview'
import { StageSpine } from '@/components/StageSpine'
import { Splitter } from '@/components/Splitter'
import { DropOverlay } from '@/components/DropOverlay'
import { ConfirmCard } from '@/components/ConfirmCard'
import { OnboardingWizard } from '@/components/OnboardingWizard'
import {
  EvidenceInspector,
  type EvidenceSelection,
  type InspectorEvidence,
} from '@/components/EvidenceInspector'
import { LocalInputDialog } from '@/components/LocalInputDialog'
import { MessageList } from '@/components/MessageList'
import { Sidebar } from '@/components/Sidebar'
import { UploadDialog } from '@/components/UploadDialog'
import {
  ApiError,
  confirmAction,
  createSession,
  fetchLlmSettings,
  fetchStatus,
  logout,
  registerLocalInput,
  startNewWorkspace,
  uploadInput,
} from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { isDesktop } from '@/lib/host'
import { clusterSelectionFromPreview } from '@/lib/selectedCluster'
import {
  clearClusterPreview,
  pendingClusterPreviewSession,
  takeClusterPreview,
} from '@/lib/selectedClusterHandoff'
import type {
  ClusterContextSelection,
  ClusterPreview,
  StatusSnapshot,
} from '@/lib/types'
import { pickResumeSession, readLastSession, rememberSession } from '@/lib/resume'
import { useLastError } from '@/lib/errorLog'
import { confirmReducer, initialConfirmState, scriptStatusForAction } from '@/lib/confirmState'
import {
  queryKeys,
  useMessages,
  useProjects,
  useSessions,
  useSidebar,
  useStages,
} from '@/lib/queries'
import { sessionWorkspace } from '@/lib/sessionWorkspace'
import { clampPaneWidth, loadPaneWidths, savePaneWidths, type PaneId } from '@/lib/paneLayout'
import { readRouteState, writeRouteState } from '@/lib/routeState'
import { useFileDrop } from '@/lib/useFileDrop'
import { loadSessionPrefs, saveSessionPrefs } from '@/lib/sessionPrefs'
import {
  collectArchivedProjectIds,
  isActiveSession,
  nextSessionAfterDelete,
} from '@/lib/sessions'
import type {
  ConfirmRequestBody,
  EnvStatus,
  KbStats,
  ResearchContextPreview,
  SessionSummary,
  WorkspaceInfo,
} from '@/lib/types'
import { useChatStore } from '@/store/chat'

const DEFAULT_KB: KbStats = { initialized: false }
const DEFAULT_ENV: EnvStatus = {
  rscript: null,
  kb_path: '',
  kb_ok: false,
  ollama: { state: 'unavailable', managed: false, detail: '' },
  ollama_start_mode: 'lazy',
}

function workspaceSummary(workspace?: WorkspaceInfo): string {
  if (!workspace) return ''
  if (workspace.kind !== 'ephemeral') {
    return `永久工作区${workspace.label ? `（${workspace.label}）` : ''}`
  }
  if (workspace.expired || workspace.remaining_seconds === 0) return '临时体验空间（已到期）'
  const hours = Math.max(1, Math.ceil((workspace.remaining_seconds ?? 0) / 3600))
  return `临时体验空间（24 小时，剩余 ${hours} 小时）`
}

export function ChatPage() {
  // 输入区本地状态：draft 属于流式输出，输入框不共用
  const [input, setInput] = useState('')
  const [discussionMode, setDiscussionMode] = useState(false)
  const lastSentDiscussionRef = useRef(false)
  /** 已预览的研究背景；发送一次后清空，下一轮必须重新选择。 */
  const [researchPreview, setResearchPreview] = useState<ResearchContextPreview | null>(null)
  const [researchHasSelection, setResearchHasSelection] = useState(false)
  const [researchPickerKey, setResearchPickerKey] = useState(0)
  /** 从运行详情装入的待发单簇资料；发送一次后清空。 */
  const [clusterPreview, setClusterPreview] = useState<ClusterPreview | null>(null)
  const [clusterRetrieval, setClusterRetrieval] = useState<string | null>(null)
  const lastSentClusterRef = useRef<ClusterContextSelection | null>(null)
  const clusterSessionRef = useRef<string | null>(null)
  const clusterAttachedRef = useRef(false)
  const restoreTargetRef = useRef<string | null>(null)
  const initialSelectionSettledRef = useRef(false)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    const field = inputRef.current
    if (!field) return
    field.style.height = 'auto'
    field.style.height = `${Math.min(field.scrollHeight, 144)}px`
  }, [input])
  /** 已请求停止（诚实文案）；busy 结束时由效果复位 */
  const [stopping, setStopping] = useState(false)
  /** 超 30s 无 store 事件（约束 3c） */
  const [slowHint, setSlowHint] = useState(false)
  /** 确认卡唯一状态源；新卡/切换会话/重新生成/新一轮输入时 reset */
  const [confirmState, dispatchConfirm] = useReducer(confirmReducer, initialConfirmState)
  const sessionId = useChatStore((s) => s.sessionId)
  const history = useChatStore((s) => s.history)
  const draft = useChatStore((s) => s.draft)
  const reasoning = useChatStore((s) => s.reasoning)
  const toggleReasoning = useChatStore((s) => s.toggleReasoning)
  const busy = useChatStore((s) => s.busy)
  const tools = useChatStore((s) => s.tools)
  const notice = useChatStore((s) => s.notice)
  const softWarn = useChatStore((s) => s.softWarn)
  const scriptCard = useChatStore((s) => s.scriptCard)
  const dataCard = useChatStore((s) => s.dataCard)
  const send = useChatStore((s) => s.send)
  const setSession = useChatStore((s) => s.setSession)
  const clearSession = useChatStore((s) => s.clearSession)
  const setScriptCard = useChatStore((s) => s.setScriptCard)
  const setDataCard = useChatStore((s) => s.setDataCard)
  const appendMessage = useChatStore((s) => s.appendMessage)
  const resume = useChatStore((s) => s.resume)
  const resyncAt = useChatStore((s) => s.resyncAt)

  const sessionsQuery = useSessions()
  const projectsQuery = useProjects()
  const messagesQuery = useMessages(sessionId)
  const sidebarQuery = useSidebar(sessionId ?? undefined)
  const stagesQuery = useStages(sessionId)
  const queryClient = useQueryClient()
  const sessions = sessionsQuery.data?.sessions ?? []
  const projects = projectsQuery.data?.projects ?? []
  const currentSession = sessions.find((s) => s.id === sessionId)
  const currentProject = projects.find((p) => p.id === currentSession?.project_id)
  const [selectedStage, setSelectedStage] = useState<string | null>(null)
  const [evidenceSelection, setEvidenceSelection] = useState<EvidenceSelection | null>(null)
  const [evidencePinned, setEvidencePinned] = useState(false)
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [inspectorVisible, setInspectorVisible] = useState(true)
  const [importOpen, setImportOpen] = useState(false)
  const [projectsVisible, setProjectsVisible] = useState(() =>
    readRouteState('/workspace', 'projectsVisible', true),
  )
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [spineVisible, setSpineVisible] = useState(true)
  const [paneWidths, setPaneWidths] = useState(loadPaneWidths)
  const [telemetry, setTelemetry] = useState<StatusSnapshot | null>(null)
  const [offline, setOffline] = useState(() => !navigator.onLine)
  const lastError = useLastError()

  useEffect(() => {
    writeRouteState('/workspace', 'projectsVisible', projectsVisible)
  }, [projectsVisible])

  useEffect(() => {
    if (!isDesktop()) return
    void fetchLlmSettings()
      .then((view) => {
        if (!view.onboarded) setShowOnboarding(true)
      })
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    const update = () => setOffline(!navigator.onLine)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
    }
  }, [])

  const resizePane = useCallback((id: PaneId, delta: number) => {
    setPaneWidths((previous) => {
      const next = { ...previous, [id]: clampPaneWidth(id, previous[id] + delta) }
      savePaneWidths(next)
      return next
    })
  }, [])

  // 视图菜单/命令面板通过统一事件切换面板显隐。
  useEffect(() => {
    const onToggle = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail
      if (detail === 'projects') setProjectsVisible((value) => !value)
      else if (detail === 'spine') setSpineVisible((value) => !value)
      else if (detail === 'inspector') setInspectorVisible((value) => !value)
    }
    window.addEventListener('cellspatio:toggle-panel', onToggle)
    return () => window.removeEventListener('cellspatio:toggle-panel', onToggle)
  }, [])

  useEffect(() => {
    if (!inspectorVisible) return
    setInspectorOpen(true)
  }, [inspectorVisible])

  useEffect(() => {
    const onImport = () => setImportOpen(true)
    window.addEventListener('cellspatio:import', onImport)
    return () => window.removeEventListener('cellspatio:import', onImport)
  }, [])

  useEffect(() => {
    let cancelled = false
    const load = () =>
      void fetchStatus()
        .then((value) => {
          if (!cancelled) setTelemetry(value)
        })
        .catch(() => undefined)
    load()
    const timer = window.setInterval(load, 15000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return
      const target =
        event.key === '1'
          ? 'pane-projects'
          : event.key === '2'
            ? 'pane-stream'
            : event.key === '3'
              ? 'pane-inspector'
              : null
      if (!target) return
      event.preventDefault()
      if (target === 'pane-projects') {
        window.dispatchEvent(new CustomEvent('cellspatio:focus-projects'))
      }
      if (target === 'pane-inspector') {
        setInspectorVisible(true)
        setInspectorOpen(true)
      }
      window.requestAnimationFrame(() => document.getElementById(target)?.focus())
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const evidenceEntries = useMemo<InspectorEvidence[]>(
    () =>
      history.flatMap((message) =>
        (message.results?.knowledge_evidence?.evidence ?? []).map((item) => ({
          ...item,
          messageId: message.id,
        })),
      ),
    [history],
  )
  const evidenceSources = useMemo(
    () => history.flatMap((message) => message.results?.knowledge_evidence?.sources ?? []),
    [history],
  )

  // ① 打开页面自动选中首个会话（一次性；已有活动会话时不覆盖）
  const autoSelectedRef = useRef(false)
  /** 无会话时正在建会话：挡住建会话期间的重复发送（busy 此时仍为 false）。 */
  const creatingSessionRef = useRef(false)
  useEffect(() => {
    if (autoSelectedRef.current) return
    // 项目未返回前无法判断哪些会话属于归档项目，等下一次 effect
    if (!projectsQuery.data) return
    // sessions 尚未返回时不能把空列表当成「没有会话」提前清掉运行入口的暂存。
    if (!sessionsQuery.data) return
    const archived = collectArchivedProjectIds(projectsQuery.data.projects)
    const all = sessionsQuery.data.sessions
    const params = new URLSearchParams(window.location.search)
    const requestedSession = params.get('session')
    const requestedProject = params.get('project')
    const requested = requestedSession
      ? all.find((session) => session.id === requestedSession)
      : requestedProject
        ? all.find((session) => session.project_id === requestedProject)
        : null
    const saved = pickResumeSession(all, readLastSession())
    const first =
      (requested && isActiveSession(requested, archived) ? requested : null) ??
      (saved && isActiveSession(saved, archived) ? saved : null) ??
      all.find((session) => isActiveSession(session, archived))
    initialSelectionSettledRef.current = true
    if (requestedSession || requestedProject) {
      window.history.replaceState({}, '', '/workspace')
    }
    if (!first) return
    autoSelectedRef.current = true
    restoreTargetRef.current = first.id
    const active = useChatStore.getState().sessionId
    if (!active || ((requestedSession || requestedProject) && active !== first.id)) {
      setSession(first.id, [])
    }
  }, [sessionsQuery.data, projectsQuery.data, setSession])

  // 桌面端记住最后打开的会话，供下次启动直接续上。
  // 回合不可续接时，服务端已落库的回答只能靠重取历史回到界面。
  useEffect(() => {
    if (!resyncAt || !sessionId) return
    void queryClient.invalidateQueries({ queryKey: queryKeys.messages(sessionId) })
  }, [resyncAt, sessionId, queryClient])

  useEffect(() => {
    if (sessionId) rememberSession(sessionId)
    setSelectedStage(null)
    setEvidenceSelection(null)
    setEvidencePinned(false)
    setInspectorOpen(false)
    setDiscussionMode(false)
    lastSentDiscussionRef.current = false
  }, [sessionId])

  useEffect(() => {
    if (!sessionId) {
      clusterSessionRef.current = null
      clusterAttachedRef.current = false
      setClusterPreview(null)
      setClusterRetrieval(null)
      lastSentClusterRef.current = null
      if (initialSelectionSettledRef.current) clearClusterPreview()
      return
    }
    // StrictMode 会在同一会话重跑 effect：同会话已处理过就不再清空刚装入的附件。
    if (clusterSessionRef.current === sessionId) {
      // StrictMode 的第二次 setup 会先被上面的通用会话复位关掉讨论模式。
      if (clusterAttachedRef.current) {
        setDiscussionMode(true)
        lastSentDiscussionRef.current = true
      }
      return
    }
    clusterSessionRef.current = sessionId
    clusterAttachedRef.current = false
    setClusterPreview(null)
    setClusterRetrieval(null)
    lastSentClusterRef.current = null
    const staged = takeClusterPreview(sessionId)
    if (staged) {
      clusterAttachedRef.current = true
      setClusterPreview(staged.preview)
      setClusterRetrieval(staged.retrievalBackend)
      setDiscussionMode(true)
      lastSentDiscussionRef.current = true
      return
    }
    const pendingSession = pendingClusterPreviewSession()
    if (
      pendingSession &&
      initialSelectionSettledRef.current &&
      pendingSession !== restoreTargetRef.current
    ) {
      clearClusterPreview()
    }
  }, [sessionId])

  useEffect(() => {
    if (evidencePinned || evidenceEntries.length === 0) return
    const latest = evidenceEntries[evidenceEntries.length - 1]
    setEvidenceSelection({
      messageId: latest.messageId,
      evidenceId: latest.evidence_id,
    })
  }, [evidenceEntries, evidencePinned])

  const selectEvidence = useCallback((messageId: number, evidenceId: string) => {
    setEvidenceSelection({ messageId, evidenceId })
  }, [])

  const followEvidence = useCallback(
    (messageId: number, evidenceId: string) => {
      if (evidencePinned) return
      setEvidenceSelection((current) =>
        current?.messageId === messageId && current.evidenceId === evidenceId
          ? current
          : { messageId, evidenceId },
      )
    },
    [evidencePinned],
  )

  // 会话激活边界：同一次激活只接纳一份历史；切回缓存会话时允许重新 hydrate。
  useEffect(() => {
    sessionWorkspace.activateSession(sessionId)
  }, [sessionId])

  // ② 历史拉取成功 → hydrate：history + soft_warn + 恢复的 pending 脚本卡。
  //    顶层 pending_script 是 restore 的权威结果（后端先取 messages 后置 expired，
  //    messages[].pending_script 状态是旧值），message_id 从携带卡片的消息取。
  useEffect(() => {
    const data = messagesQuery.data
    if (!data) return
    const state = useChatStore.getState()
    if (
      !sessionWorkspace.acceptsHistory({
        data,
        busy: state.busy,
        currentSessionId: state.sessionId,
        history: state.history,
      })
    ) {
      return
    }
    // 只刷历史：同会话刷新不能走“切会话”语义，确认卡与输入草稿必须保留。
    useChatStore.setState({ history: data.messages })
    if (data.soft_warn) useChatStore.setState({ softWarn: true })
    if (data.pending_script) {
      const holder = [...data.messages].reverse().find((m) => m.pending_script !== null)
      setScriptCard({ ...data.pending_script, message_id: holder?.id ?? -1 })
    }
    // 历史先落地再续接：否则 resume 置 busy 会让这次 hydrate 被拒，旧快照回填覆盖回答。
    void resume()
    // busy 期间跳过后，本轮结束时必须重新尝试，否则历史永远不会 hydrate。
  }, [messagesQuery.data, setScriptCard, busy, resume])

  // ②-b 当前展示卡的 message_id 变化（恢复出新卡/换卡）→ 丢弃上一张卡的失败/成功态；
  //      同一 message_id 的 status 回写不算换卡。scriptCard 优先，与 ConfirmCard 一致。
  const activeCardId = scriptCard?.message_id ?? dataCard?.message_id ?? null
  const activeCardIdRef = useRef(activeCardId)
  useEffect(() => {
    if (activeCardIdRef.current === activeCardId) return
    activeCardIdRef.current = activeCardId
    dispatchConfirm({ type: 'reset' })
  }, [activeCardId])

  // ③ busy 收尾 → 复位输入区提示（stopping / slowHint 只在本轮内有意义）
  useEffect(() => {
    if (busy) return
    setStopping(false)
    setSlowHint(false)
  }, [busy])

  // ③-b 一轮结束（完成/中断/报错收尾）→ 重取会话列表，让本轮自动标题立刻出现。
  //      只在 true→false 边界触发；不动流、不动确认卡与草稿。
  const wasBusyRef = useRef(false)
  useEffect(() => {
    const wasBusy = wasBusyRef.current
    wasBusyRef.current = busy
    if (!wasBusy || busy) return
    void queryClient.invalidateQueries({ queryKey: queryKeys.sessions() })
    if (sessionId) void queryClient.invalidateQueries({ queryKey: queryKeys.stages(sessionId) })
  }, [busy, queryClient, sessionId])

  // ④ 请求停止（按钮 + Esc 共用）：只置 abort 与诚实文案，busy 等 onEnd 收尾
  const requestStop = useCallback(() => {
    const state = useChatStore.getState()
    if (!state.busy) return
    setStopping(true)
    state.stop()
  }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.querySelector('[role="dialog"]')) requestStop()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [requestStop])

  // ⑤ 超 30s 无 store 事件（SSE 未推进）→ 「仍在执行，可能耗时较久」
  const lastEventRef = useRef(0)
  useEffect(
    () =>
      useChatStore.subscribe(() => {
        lastEventRef.current = Date.now()
      }),
    [],
  )
  useEffect(() => {
    if (!busy) return
    lastEventRef.current = Date.now()
    const timer = setInterval(() => {
      if (Date.now() - lastEventRef.current >= 30_000) setSlowHint(true)
    }, 1_000)
    return () => clearInterval(timer)
  }, [busy])

  async function handleSend(): Promise<void> {
    const prompt = input.trim()
    if (!prompt || busy) return
    if (researchHasSelection && !researchPreview) {
      useChatStore.getState().setNotice({ kind: 'info', text: '请先预览本轮研究背景' })
      return
    }
    if (!sessionId) {
      // 建会话是异步的：期间 busy 仍为 false，必须自己挡住重复回车/双击，
      // 否则会建出两个会话，其中一条提问被静默丢弃。
      if (creatingSessionRef.current) return
      creatingSessionRef.current = true
      try {
        const { session } = await createSession(undefined, null)
        refreshNavigation()
        switchTo(session.id)
      } catch (err) {
        const text = err instanceof ApiError ? err.message : '新建会话失败'
        useChatStore.getState().setNotice({ kind: 'error', text })
        return
      } finally {
        creatingSessionRef.current = false
      }
    }
    const sentPrompt = prompt
    const clusterSelection = clusterPreview ? clusterSelectionFromPreview(clusterPreview) : undefined
    setInput('')
    dispatchConfirm({ type: 'reset' })
    const selection = researchPreview
      ? {
          project_id: researchPreview.project_id,
          version: researchPreview.version,
          fields: researchPreview.fields,
        }
      : undefined
    setResearchPreview(null)
    setResearchHasSelection(false)
    setResearchPickerKey((key) => key + 1)
    clusterAttachedRef.current = false
    setClusterPreview(null)
    setClusterRetrieval(null)
    const useDiscussion = discussionMode || clusterSelection !== undefined
    lastSentDiscussionRef.current = useDiscussion
    lastSentClusterRef.current = clusterSelection ?? null
    await send(prompt, selection, undefined, useDiscussion, clusterSelection)
    const notice = useChatStore.getState().notice
    if (clusterSelection && notice?.code === 'cluster-context-rejected') {
      setInput(sentPrompt)
      lastSentClusterRef.current = null
      useChatStore.getState().setNotice({
        kind: 'info',
        text: '所选簇资料已变化或失效，请回到运行详情重新预览后再发送。',
      })
    }
  }

  /** 约束 1 重试：重发本会话最后一条用户消息 */
  function handleRetry(): void {
    const state = useChatStore.getState()
    if (state.busy) return
    const history = state.history
    const lastUserAt = history.reduce((at, m, i) => (m.role === 'user' ? i : at), -1)
    if (lastUserAt < 0) return
    dispatchConfirm({ type: 'reset' })
    // 复用提交身份：服务端若已收到同一轮，会回放而不是再跑一次模型。
    void send(
      history[lastUserAt].content,
      undefined,
      state.lastSubmissionId ?? undefined,
      lastSentDiscussionRef.current,
      lastSentClusterRef.current ?? undefined,
    )
  }

  /** 确认执行：先派发 submit（覆盖旧失败态）；成功按 action 回写卡片状态 / 清卡（T7 契约） */
  async function handleConfirm(body: ConfirmRequestBody): Promise<void> {
    dispatchConfirm({ type: 'submit', action: body.action })
    const scriptStatus = scriptStatusForAction(body.action)
    const currentCards = () => {
      const state = useChatStore.getState()
      return { scriptCard: state.scriptCard, dataCard: state.dataCard }
    }
    const submitted = sessionWorkspace.captureConfirmation(
      body.action,
      useChatStore.getState().sessionId ?? '',
      currentCards(),
    )
    try {
      const { message } = await confirmAction(body)
      const state = useChatStore.getState()
      if (
        !sessionWorkspace.acceptsConfirmation(submitted, state.sessionId, {
          scriptCard: state.scriptCard,
          dataCard: state.dataCard,
        })
      ) {
        // 导致身份失效的切会话/换卡已经复位过确认态；这里若再 reset，会误清
        // 新会话随后发起的在途确认，使按钮提前解锁并允许重复提交。
        return
      }
      appendMessage(message)
      if (scriptStatus === null) {
        setDataCard(null)
      } else {
        const card = useChatStore.getState().scriptCard
        if (card) {
          setScriptCard({
            ...card,
            status: scriptStatus,
          })
        }
      }
      dispatchConfirm({ type: 'success' })
    } catch (err) {
      const state = useChatStore.getState()
      if (
        !sessionWorkspace.acceptsConfirmation(submitted, state.sessionId, {
          scriptCard: state.scriptCard,
          dataCard: state.dataCard,
        })
      ) {
        return
      }
      dispatchConfirm({
        type: 'failure',
        error: err instanceof ApiError ? err.message : '确认执行失败',
      })
    }
  }

  /** 重新生成：用 pending_script.user_request 再发一轮（不是 confirm 动作） */
  function handleRegen(): void {
    const card = useChatStore.getState().scriptCard
    if (!card) return
    dispatchConfirm({ type: 'reset' })
    lastSentClusterRef.current = null
    void send(card.user_request)
  }

  /** 切换会话：先停旧流（防事件串台）再复位；重复选中当前会话不重置历史 */
  const switchTo = useCallback(
    (id: string) => {
      if (id === useChatStore.getState().sessionId) return
      clearClusterPreview()
      setStopping(false)
      setSlowHint(false)
      dispatchConfirm({ type: 'reset' })
      setSession(id, [])
    },
    [setSession],
  )

  const refreshNavigation = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.sessions() })
    queryClient.invalidateQueries({ queryKey: queryKeys.projects() })
  }, [queryClient])

  useEffect(() => {
    window.addEventListener('cellspatio:refresh-navigation', refreshNavigation)
    return () => window.removeEventListener('cellspatio:refresh-navigation', refreshNavigation)
  }, [refreshNavigation])

  useEffect(() => {
    const openSession = (event: Event) => {
      const id = (event as CustomEvent<string>).detail
      if (id) switchTo(id)
    }
    const openProject = (event: Event) => {
      const projectId = (event as CustomEvent<string>).detail
      const first = sessions.find((session) => session.project_id === projectId)
      if (first) switchTo(first.id)
    }
    window.addEventListener('cellspatio:open-session', openSession)
    window.addEventListener('cellspatio:open-project', openProject)
    return () => {
      window.removeEventListener('cellspatio:open-session', openSession)
      window.removeEventListener('cellspatio:open-project', openProject)
    }
  }, [sessions, switchTo])

  const handleCreated = useCallback(
    (session: SessionSummary) => {
      refreshNavigation()
      switchTo(session.id)
    },
    [refreshNavigation, switchTo],
  )

  const handleDeleted = useCallback(
    (id: string) => {
      refreshNavigation()
      if (useChatStore.getState().sessionId !== id) return
      const next = nextSessionAfterDelete(
        sessionsQuery.data?.sessions ?? [],
        projectsQuery.data?.projects ?? [],
        id,
      )
      if (next) {
        switchTo(next)
        return
      }
      clearSession()
      clearClusterPreview()
      dispatchConfirm({ type: 'reset' })
      setStopping(false)
      setSlowHint(false)
    },
    [clearSession, refreshNavigation, sessionsQuery.data, projectsQuery.data, switchTo],
  )

  /** 本地输入：无会话时先建会话；QC 成功后靠消息失效刷新出证据与复核链。 */
  const handleLocalInput = useCallback(
    async (path: string) => {
      let id = useChatStore.getState().sessionId
      if (!id) {
        const { session } = await createSession('本地 10x 数据', null)
        id = session.id
        handleCreated({
          id: session.id,
          title: session.title,
          title_source: session.title_source,
          updated_at: session.updated_at,
          message_count: 0,
          project_id: session.project_id,
          pinned: session.pinned,
          archived_at: session.archived_at,
        })
      }
      await registerLocalInput(id, path)
      void queryClient.invalidateQueries({ queryKey: queryKeys.messages(id) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.sessions() })
    },
    [handleCreated, queryClient],
  )

  const handleUpload = useCallback(
    async (file: File) => {
      let id = useChatStore.getState().sessionId
      if (!id) {
        const { session } = await createSession('上传 10x 数据', null)
        id = session.id
        handleCreated({
          id: session.id,
          title: session.title,
          title_source: session.title_source,
          updated_at: session.updated_at,
          message_count: 0,
          project_id: session.project_id,
          pinned: session.pinned,
          archived_at: session.archived_at,
        })
      }
      await uploadInput(id, file)
      void queryClient.invalidateQueries({ queryKey: queryKeys.messages(id) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.sessions() })
    },
    [handleCreated, queryClient],
  )

  const kbStats = sidebarQuery.data?.kb_stats ?? DEFAULT_KB
  const env = sidebarQuery.data?.env ?? DEFAULT_ENV
  const workspace = sidebarQuery.data?.workspace
  const desktop = isDesktop()
  const fileDrop = useFileDrop({
    accept: (file) => /\.(csv|zip)$/i.test(file.name),
    onFiles: (files) => handleUpload(files[0]),
    rejectMessage: (file) => `只支持 CSV 或 ZIP 文件：${file.name}`,
  })

  useEffect(() => {
    if (!desktop || !sessionId) return
    const prefs = loadSessionPrefs(sessionId)
    setSelectedStage(prefs.stageId)
    setInspectorOpen(prefs.inspectorOpen)
    setEvidencePinned(prefs.inspectorPinned)
  }, [desktop, sessionId])

  useEffect(() => {
    if (!desktop || !sessionId) return
    saveSessionPrefs(sessionId, {
      ...loadSessionPrefs(sessionId),
      stageId: selectedStage,
      inspectorOpen,
      inspectorPinned: evidencePinned,
    })
  }, [desktop, sessionId, selectedStage, inspectorOpen, evidencePinned])

  useEffect(() => {
    if (!desktop || !sessionId) return
    const initial = loadSessionPrefs(sessionId)
    const node = document.querySelector<HTMLElement>('[data-testid="message-list"]')
    const restore = () => {
      const current = document.querySelector<HTMLElement>('[data-testid="message-list"]')
      if (!current || initial.scrollTop <= 0) return false
      current.scrollTop = initial.scrollTop
      return true
    }
    // 历史异步加载，首次挂载时列表还是空的；等子节点出现后再恢复滚动位置。
    const observer = new MutationObserver(() => {
      if (restore()) {
        observer.disconnect()
      }
    })
    if (!restore()) observer.observe(node ?? document.body, { childList: true, subtree: true })
    const onScroll = () => {
      const current = document.querySelector<HTMLElement>('[data-testid="message-list"]')
      if (current) saveSessionPrefs(sessionId, { ...loadSessionPrefs(sessionId), scrollTop: current.scrollTop })
    }
    node?.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      observer.disconnect()
      node?.removeEventListener('scroll', onScroll)
    }
  }, [desktop, sessionId])

  const workspaceExpired =
    !desktop &&
    Boolean(
      workspace?.expired ||
        workspace?.remaining_seconds === 0 ||
        (sidebarQuery.error instanceof ApiError && sidebarQuery.error.status === 410),
    )

  async function handleNewTrial(): Promise<void> {
    await startNewWorkspace()
    queryClient.clear()
    window.location.assign('/workspace')
  }

  return (
    <div
      className="workspace relative flex min-h-0 flex-1 flex-col overflow-hidden bg-background text-foreground"
      {...fileDrop.handlers}
    >
      <DropOverlay active={fileDrop.dragActive} />
      {fileDrop.message && (
        <div role="alert" className="border-b border-[color:var(--review)] bg-card px-3 py-1.5 text-xs">
          {fileDrop.message}
        </div>
      )}
      {offline && (
        <div role="alert" className="border-b border-[color:var(--review)] bg-card px-3 py-1.5 text-xs">
          网络已断开：本地分析与已有结果仍可用；知识检索不可用。
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <Sidebar
        sessions={sessions}
        projects={projects}
        activeId={sessionId}
        kbStats={kbStats}
        env={env}
        loading={sessionsQuery.isLoading}
        onSelect={switchTo}
        onCreated={handleCreated}
        onDeleted={handleDeleted}
        onArchived={handleDeleted}
        onChanged={refreshNavigation}
        collapsed={!projectsVisible}
        style={{ width: paneWidths.projects }}
      />
      {projectsVisible && (
        <Splitter
          ariaLabel="调整项目栏宽度"
          onResize={(delta) => resizePane('projects', delta)}
          className="hidden md:block"
        />
      )}
      {spineVisible && (
        <>
          <StageSpine
            stages={stagesQuery.data?.stages ?? []}
            loading={stagesQuery.isLoading}
            selected={selectedStage}
            onSelect={(stage) => setSelectedStage(stage.id)}
            style={{ width: paneWidths.spine }}
          />
          <Splitter
            ariaLabel="调整阶段脊柱宽度"
            onResize={(delta) => resizePane('spine', delta)}
            className="hidden md:block"
          />
        </>
      )}
      <main
        id="pane-stream"
        tabIndex={-1}
        className="flex min-h-0 min-w-0 flex-1 flex-col outline-none"
        onClickCapture={(event) => {
          const anchor = (event.target as HTMLElement).closest('a[href^="#evidence-"]')
          const match = /^#evidence-(\d+)-(.+)$/.exec(anchor?.getAttribute('href') ?? '')
          if (!match) return
          event.preventDefault()
          selectEvidence(Number(match[1]), match[2])
          setInspectorVisible(true)
          setInspectorOpen(true)
        }}
      >
        {workspaceExpired && (
          <div
            role="alert"
            className="motion-fade flex shrink-0 items-center justify-between gap-3 border-b border-border bg-muted px-5 py-3 text-sm md:px-9"
          >
            <span>临时体验空间已到期，数据将在清理后删除。</span>
            <button
              type="button"
              className="rounded-md border px-3 py-1.5"
              onClick={() => void handleNewTrial()}
            >
              新建临时空间
            </button>
          </div>
        )}
        <header className="workspace-header flex shrink-0 items-center justify-between gap-4 border-b border-border px-5 py-2.5 md:px-7">
          <div className="min-w-0">
            <p className="text-[11px] text-muted-foreground">
              <span className="font-medium text-foreground">{currentSession?.title ?? '新会话'}</span>
              <span className="ml-2">{busy ? '正在执行' : '等待输入'}</span>
              {currentProject && <span className="ml-2">项目 {currentProject.label}</span>}
              {history.length > 0 && <span className="ml-2">{history.length} 条记录</span>}
              {workspace && !desktop && <span className="ml-2">{workspaceSummary(workspace)}</span>}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {evidenceEntries.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setInspectorVisible(true)
                  setInspectorOpen(true)
                }}
                className="rounded-lg px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground xl:hidden"
              >
                证据 {evidenceEntries.length}
              </button>
            )}
            {!desktop && workspace?.principal_kind === 'account' && (
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                onClick={() => {
                  void logout().then(() => {
                    // 登出后旧流不能再把挂起记录写回 sessionStorage。
                    clearSession()
                    navigate('/')
                  })
                }}
              >
                <LogOut className="size-3.5" />
                退出
              </button>
            )}
            {workspace?.kind !== 'ephemeral' && (
              <LocalInputDialog
                onSubmit={handleLocalInput}
                defaultPath={currentProject?.root_path ?? ''}
              />
            )}
            {(workspace?.kind === 'ephemeral' || desktop) && (
              <UploadDialog open={importOpen} onOpenChange={setImportOpen} onSubmit={handleUpload} />
            )}
          </div>
        </header>
        <MessageList
          key={sessionId}
          historyReady={!messagesQuery.isLoading}
          onQcRecorded={() => {
            void queryClient.invalidateQueries({ queryKey: queryKeys.messages(sessionId ?? '') })
            void queryClient.invalidateQueries({ queryKey: queryKeys.sessions() })
          }}
          messages={history}
          draft={draft}
          reasoning={reasoning}
          onToggleReasoning={toggleReasoning}
          busy={busy}
          tools={tools}
          hideStatus={stopping || slowHint}
          notice={notice}
          softWarn={softWarn}
          projectId={currentSession?.project_id}
          onRetry={handleRetry}
          onStarter={(prompt, discussion) => {
            setInput(prompt)
            setDiscussionMode(discussion ?? false)
            inputRef.current?.focus()
          }}
          onSelectEvidence={selectEvidence}
          onEvidenceInView={followEvidence}
        />
        {(scriptCard || dataCard) && (
          <div
            data-testid="confirm-dock"
            className="confirm-dock max-h-[35dvh] min-h-0 shrink overflow-y-auto border-t border-border bg-card px-5 py-3 md:px-9"
          >
            <ConfirmCard
              scriptCard={scriptCard}
              dataCard={dataCard}
              busy={busy}
              confirmState={confirmState}
              onConfirm={handleConfirm}
              onRegen={handleRegen}
            />
          </div>
        )}
        {/* 输入区：状态行只看 store.busy（约束 2），停止文案不承诺瞬时取消（约束 3） */}
        <div className="composer shrink-0 px-5 pb-3 pt-2 md:px-9">
          <div className="mx-auto max-w-6xl">
          {busy && stopping && (
            <p className="mb-1.5 text-xs text-muted-foreground">
              已请求停止，正在结束当前步骤…（工具执行中无法立即中断）
            </p>
          )}
          {busy && slowHint && (
            <p className="mb-1.5 text-xs text-muted-foreground">仍在执行，可能耗时较久</p>
          )}
          <div className="composer-shell rounded-xl border border-border bg-card px-3 pb-2 pt-2">
          {clusterPreview ? (
            <SelectedClusterAttachment
              preview={clusterPreview}
              retrievalBackend={clusterRetrieval}
              onRemove={() => {
                clusterAttachedRef.current = false
                setClusterPreview(null)
                setClusterRetrieval(null)
                lastSentClusterRef.current = null
              }}
            />
          ) : null}
          <ResearchContextPicker
            key={researchPickerKey}
            projectId={currentProject?.id ?? null}
            sessionId={sessionId}
            onPreview={setResearchPreview}
            onSelectionChange={setResearchHasSelection}
          />
          {researchHasSelection && !researchPreview && (
            <p className="mb-1.5 text-xs text-destructive">已选研究背景，请先点“预览本轮引用”再发送。</p>
          )}
          <div className="flex items-end gap-2">
            <textarea
              ref={inputRef}
              name="message-input"
              autoComplete="off"
              aria-label="输入你的问题"
              placeholder="描述你的数据、样本或分析目标…"
              rows={1}
              className="composer-input min-h-12 min-w-0 flex-1 resize-none rounded-md bg-transparent px-2 py-3 text-base leading-6 focus-visible:outline-none"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                // Enter 发送 / Shift+Enter 换行；IME 组合期回车不发送
                if (e.key !== 'Enter' || e.shiftKey) return
                if (e.nativeEvent.isComposing) return
                e.preventDefault()
                handleSend()
              }}
            />
            {busy ? (
              <button
                type="button"
                onClick={requestStop}
                disabled={stopping}
                className="min-h-11 rounded-lg border border-border px-4 py-2 text-sm hover:bg-muted disabled:opacity-50"
              >
                <Square className="mr-1 inline size-3 fill-current" aria-hidden="true" />
                停止
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSend}
                disabled={!input.trim() || (researchHasSelection && !researchPreview)}
                className="min-h-11 rounded-lg bg-primary px-4 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
              >
                <ArrowUp className="mr-1 inline size-4" aria-hidden="true" />
                发送
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              aria-pressed={discussionMode}
              onClick={() => {
                if (clusterPreview) {
                  useChatStore.getState().setNotice({
                    kind: 'info',
                    text: '引用所选簇资料需要保持只读方法讨论。',
                  })
                  return
                }
                setDiscussionMode((v) => !v)
              }}
              className={
                discussionMode
                  ? 'mt-1 flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs text-primary-foreground'
                  : 'mt-1 flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground'
              }
            >
              <BookOpen className="size-3" aria-hidden="true" />
              只读方法讨论
            </button>
            <ComposerModelPicker />
          </div>
          </div>
          <p className="composer-help mt-2 text-xs text-muted-foreground">Enter 发送，Shift + Enter 换行；分析须独立授权。</p>
          </div>
        </div>
      </main>
      {inspectorVisible && evidenceEntries.length > 0 && (
        <>
          <Splitter
            ariaLabel="调整证据检查器宽度"
            onResize={(delta) => resizePane('inspector', -delta)}
            className="hidden xl:block"
          />
          <EvidenceInspector
            entries={evidenceEntries}
            sources={evidenceSources}
            selected={evidenceSelection}
            onSelect={(selection) => selectEvidence(selection.messageId, selection.evidenceId)}
            pinned={evidencePinned}
            onTogglePin={() => setEvidencePinned((value) => !value)}
            open={inspectorOpen}
            onClose={() => setInspectorOpen(false)}
            style={{ width: paneWidths.inspector, maxWidth: '92vw' }}
          />
        </>
      )}
      </div>
      {isDesktop() && (
        <OnboardingWizard open={showOnboarding} onClose={() => setShowOnboarding(false)} />
      )}
      <StatusBar
        items={[
          {
            ok: telemetry ? true : undefined,
            label: telemetry ? '服务 正常' : '服务 检测中',
            detail: telemetry ? `API 正常；活动运行 ${telemetry.active_runs} 个。` : '正在读取服务状态…',
          },
          {
            ok: telemetry ? telemetry.model_configured : undefined,
            label: `模型 ${telemetry?.model ?? '未知'}`,
            detail: telemetry
              ? telemetry.model_configured
                ? `当前模型：${telemetry.model ?? '未知'}。`
                : '尚未配置模型，回答会降级为关键词匹配。'
              : '正在读取模型状态…',
          },
          {
            ok: kbStats.initialized,
            label: `知识库 ${kbStats.initialized ? '已初始化' : '未初始化'}`,
            detail: `后端：${telemetry?.knowledge_backend ?? '未知'}；检索初始化：${kbStats.initialized ? '是' : '否'}。`,
          },
          {
            label:
              telemetry?.disk_free != null
                ? `磁盘 ${(telemetry.disk_free / 1024 ** 3).toFixed(1)} GB 可用`
                : '磁盘 未知',
            detail:
              telemetry?.disk_free != null && telemetry.disk_total
                ? `数据目录所在磁盘可用 ${(telemetry.disk_free / 1024 ** 3).toFixed(1)} GB / 共 ${(telemetry.disk_total / 1024 ** 3).toFixed(0)} GB。`
                : '无法读取磁盘信息。',
          },
          {
            ok: Boolean(env.rscript),
            label: `Rscript ${env.rscript ? '可用' : '缺失'}`,
            detail: env.rscript ? `路径：${env.rscript}` : '未找到 Rscript，R 分析不可用。',
          },
          {
            label: telemetry ? `运行 ${telemetry.active_runs}` : '运行 未知',
            detail:
              telemetry?.active_titles.length
                ? telemetry.active_titles.join('\n')
                : '当前没有运行中的分析。',
          },
          {
            ok: lastError === null,
            label: lastError ? '最近错误 1' : '最近错误 无',
            detail: lastError ?? '没有记录到后台错误。',
          },
        ]}
        right={APP_VERSION}
      />
    </div>
  )
}
