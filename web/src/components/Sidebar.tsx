import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  Archive,
  ChevronDown,
  FolderPlus,
  History,
  Menu,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  Plus,
  Search,
  Trash2,
} from 'lucide-react'
import {
  ApiError,
  clearProjectBackground,
  createProject,
  createSession,
  deleteSession,
  fetchProjectUsage,
  fetchSessionUsage,
  saveProjectBackground,
  updateProject,
  updateSession,
} from '@/lib/api'
import type {
  EnvStatus,
  KbStats,
  Project,
  ProjectBackground,
  SessionSummary,
  UsageSummary,
} from '@/lib/types'
import { groupSessions } from '@/lib/sessionGroups'
import { navigate } from '@/lib/navigation'
import { isDesktop } from '@/lib/host'
import { loadSessionPrefs, saveSessionPrefs } from '@/lib/sessionPrefs'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ContextMenu, type ContextMenuItem } from '@/components/ContextMenu'
import { InlineRename } from '@/components/InlineRename'
import { cn } from '@/lib/utils'
import { MOTION_MS, prefersReducedMotion } from '@/lib/motion'
import { RESEARCH_FIELDS, type ResearchField } from '@/lib/researchContext'
import { queryKeys, useProjectBackground } from '@/lib/queries'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

export interface SidebarProps {
  sessions: SessionSummary[]
  projects?: Project[]
  activeId: string | null
  kbStats: KbStats
  env: EnvStatus
  loading?: boolean
  onSelect: (sessionId: string) => void
  onCreated: (session: SessionSummary) => void
  onDeleted: (sessionId: string) => void
  onArchived?: (sessionId: string) => void
  onChanged?: () => void
  collapsed?: boolean
  style?: CSSProperties
}

function Dot({ ok, testId }: { ok: boolean; testId: string }) {
  return (
    <span
      data-testid={testId}
      data-state={ok ? 'ok' : 'error'}
      className={`inline-block size-2 rounded-full ${ok ? 'bg-emerald-500' : 'bg-red-500'}`}
    />
  )
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = bytes / 1024
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index += 1
  }
  return `${value.toFixed(1)} ${units[index]}`
}

export function Sidebar({
  sessions,
  projects = [],
  activeId,
  kbStats,
  env,
  loading,
  onSelect,
  onCreated,
  onDeleted,
  onArchived,
  onChanged,
  collapsed = false,
  style,
}: SidebarProps) {
  const [mobileOpen, setMobileOpen] = useState(false)
  const [mobileClosing, setMobileClosing] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<SessionSummary | null>(null)
  const [pendingProjectDelete, setPendingProjectDelete] = useState<Project | null>(null)
  const [pendingSession, setPendingSession] = useState<SessionSummary | null>(null)
  const [pendingProject, setPendingProject] = useState<Project | null>(null)
  const [pendingRename, setPendingRename] = useState<SessionSummary | null>(null)
  const [renameTitle, setRenameTitle] = useState('')
  const [renameError, setRenameError] = useState<string | null>(null)
  const [newProjectOpen, setNewProjectOpen] = useState(false)
  const [collapsedProjects, setCollapsedProjects] = useState<Set<string>>(new Set())
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [createError, setCreateError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [projectLabel, setProjectLabel] = useState('')
  const [projectRoot, setProjectRoot] = useState('')
  const [editLabel, setEditLabel] = useState('')
  const [editRoot, setEditRoot] = useState('')
  const [moveTarget, setMoveTarget] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const [usage, setUsage] = useState<UsageSummary | null>(null)
  const [usageLoading, setUsageLoading] = useState(false)
  const [usageError, setUsageError] = useState<string | null>(null)
  const [background, setBackground] = useState<ProjectBackground | null>(null)
  const [backgroundFields, setBackgroundFields] = useState<Record<string, string>>({})
  const [backgroundError, setBackgroundError] = useState<string | null>(null)
  const [backgroundNotice, setBackgroundNotice] = useState<string | null>(null)
  const [confirmClearBackground, setConfirmClearBackground] = useState(false)
  const [contextMenu, setContextMenu] = useState<
    { x: number; y: number; session?: SessionSummary; project?: Project } | null
  >(null)
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null)
  const [editingProjectId, setEditingProjectId] = useState<string | null>(null)
  const usageRequest = useRef(0)
  const queryClient = useQueryClient()
  const backgroundQuery = useProjectBackground(pendingProject?.id ?? null)
  const backgroundLoading = backgroundQuery.isFetching
  const openProjectId = useRef<string | null>(null)
  const mobileCloseTimer = useRef<number | null>(null)

  useEffect(
    () => () => {
      if (mobileCloseTimer.current !== null) window.clearTimeout(mobileCloseTimer.current)
    },
    [],
  )

  useEffect(() => {
    openProjectId.current = pendingProject?.id ?? null
  }, [pendingProject])

  useEffect(() => {
    const value = backgroundQuery.data?.background
    if (!value || !pendingProject) return
    setBackground(value)
    setBackgroundFields(
      Object.fromEntries(RESEARCH_FIELDS.map(({ key }) => [key, value[key] ?? ''])),
    )
  }, [backgroundQuery.data, pendingProject])

  useEffect(() => {
    if (backgroundQuery.error) {
      setBackgroundError(
        errorMessage(backgroundQuery.error, '读取研究背景失败'),
      )
    }
  }, [backgroundQuery.error])

  /** 关闭前留出反向滑出时间；减少动效时立即关闭。 */
  function closeMobile() {
    if (mobileCloseTimer.current !== null) return
    if (prefersReducedMotion()) {
      setMobileOpen(false)
      setMobileClosing(false)
      return
    }
    setMobileClosing(true)
    mobileCloseTimer.current = window.setTimeout(() => {
      mobileCloseTimer.current = null
      setMobileOpen(false)
      setMobileClosing(false)
    }, MOTION_MS.enter)
  }

  function handleMobileOpenChange(open: boolean) {
    if (!open) {
      closeMobile()
      return
    }
    if (mobileCloseTimer.current !== null) {
      window.clearTimeout(mobileCloseTimer.current)
      mobileCloseTimer.current = null
    }
    setMobileClosing(false)
    setMobileOpen(true)
  }

  useEffect(() => {
    const focusProjects = () => {
      if (window.matchMedia('(max-width: 767px)').matches) setMobileOpen(true)
    }
    window.addEventListener('cellspatio:focus-projects', focusProjects)
    return () => window.removeEventListener('cellspatio:focus-projects', focusProjects)
  }, [])

  const {
    query,
    activeSessions,
    archivedSessions,
    activeProjects,
    archivedProjects,
    pinnedSessions,
    ungroupedSessions,
    projectSessions,
  } = groupSessions(sessions, projects, search)

  function toggleProject(projectId: string) {
    setCollapsedProjects((previous) => {
      const next = new Set(previous)
      if (next.has(projectId)) next.delete(projectId)
      else next.add(projectId)
      return next
    })
  }

  async function handleCreate(projectId?: string | null) {
    setCreateError(null)
    try {
      const { session } = await createSession(undefined, projectId)
      onCreated({
        id: session.id,
        title: session.title,
        title_source: session.title_source,
        updated_at: session.updated_at,
        message_count: 0,
        project_id: session.project_id,
        pinned: session.pinned,
        archived_at: session.archived_at,
      })
      setPendingProject(null)
      closeMobile()
    } catch (err) {
      setCreateError(errorMessage(err, '新建会话失败'))
    }
  }

  async function handleConfirmDelete() {
    if (!pendingDelete) return
    setDeleteError(null)
    try {
      await deleteSession(pendingDelete.id)
      const id = pendingDelete.id
      setPendingDelete(null)
      onDeleted(id)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除会话失败'))
    }
  }

  async function handleCreateProject() {
    setActionError(null)
    if (!projectLabel.trim() && !projectRoot.trim()) {
      setActionError('项目名不能为空')
      return
    }
    try {
      await createProject(projectLabel.trim() || null, projectRoot.trim() || null)
      setNewProjectOpen(false)
      setProjectLabel('')
      setProjectRoot('')
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '新建项目失败'))
    }
  }

  async function loadUsage(scope: 'session' | 'project', id: string) {
    const request = ++usageRequest.current
    setUsage(null)
    setUsageError(null)
    setUsageLoading(true)
    try {
      const summary =
        scope === 'session'
          ? await fetchSessionUsage(id)
          : await fetchProjectUsage(id)
      if (request !== usageRequest.current) return
      setUsage(summary)
    } catch (err) {
      if (request !== usageRequest.current) return
      setUsageError(errorMessage(err, '统计占用失败'))
    } finally {
      if (request === usageRequest.current) setUsageLoading(false)
    }
  }

  async function handleSaveBackground() {
    if (!pendingProject || !background) return
    const projectId = pendingProject.id
    const body = Object.fromEntries(
      RESEARCH_FIELDS.map(({ key }) => [key, (backgroundFields[key] ?? '').trim() || null]),
    ) as Record<ResearchField, string | null>
    setBackgroundError(null)
    setBackgroundNotice(null)
    setConfirmClearBackground(false)
    try {
      const { background: saved } = await saveProjectBackground(projectId, body)
      void queryClient.invalidateQueries({
        queryKey: queryKeys.projectBackground(projectId),
      })
      if (openProjectId.current !== projectId) return
      setBackground(saved)
      setBackgroundFields(
        Object.fromEntries(RESEARCH_FIELDS.map(({ key }) => [key, saved[key] ?? ''])),
      )
      setBackgroundNotice(`已保存，当前版本 ${saved.version}`)
    } catch (err) {
      if (openProjectId.current !== projectId) return
      setBackgroundError(errorMessage(err, '保存研究背景失败'))
    }
  }

  async function handleClearBackground() {
    if (!pendingProject) return
    const projectId = pendingProject.id
    if (!confirmClearBackground) {
      setConfirmClearBackground(true)
      return
    }
    setBackgroundError(null)
    setBackgroundNotice(null)
    try {
      const { background: cleared } = await clearProjectBackground(projectId)
      void queryClient.invalidateQueries({
        queryKey: queryKeys.projectBackground(projectId),
      })
      if (openProjectId.current !== projectId) return
      setBackground(cleared)
      setBackgroundFields(
        Object.fromEntries(RESEARCH_FIELDS.map(({ key }) => [key, cleared[key] ?? ''])),
      )
      setConfirmClearBackground(false)
      setBackgroundNotice(`已清空，当前版本 ${cleared.version}`)
    } catch (err) {
      if (openProjectId.current !== projectId) return
      setBackgroundError(errorMessage(err, '清空研究背景失败'))
    }
  }

  function usageLine() {
    if (usageLoading) return '正在统计占用…'
    if (usageError) return usageError
    if (!usage) return null
    return `占用：${formatBytes(usage.bytes)}，${usage.files.toLocaleString()} 个文件`
  }

  function openProject(project: Project) {
    setPendingProject(project)
    setEditLabel(project.label)
    setEditRoot(project.root_path ?? '')
    setActionError(null)
    void loadUsage('project', project.id)
    setBackground(null)
    setBackgroundFields({})
    setBackgroundError(null)
    setBackgroundNotice(null)
    setConfirmClearBackground(false)
  }

  async function handleSaveProject() {
    if (!pendingProject) return
    setActionError(null)
    if (!editLabel.trim()) {
      setActionError('项目名不能为空')
      return
    }
    const body: { label?: string; root_path?: string | null } = {}
    if (editLabel.trim() !== pendingProject.label) body.label = editLabel.trim()
    if ((editRoot.trim() || null) !== (pendingProject.root_path || null)) {
      body.root_path = editRoot.trim() || null
    }
    try {
      if (Object.keys(body).length) {
        await updateProject(pendingProject.id, body)
      }
      setPendingProject(null)
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '保存项目失败'))
    }
  }

  async function handleArchiveProject() {
    if (!pendingProject) return
    setActionError(null)
    try {
      await updateProject(pendingProject.id, { archived: true })
      setPendingProject(null)
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '归档项目失败'))
    }
  }

  function openSession(session: SessionSummary) {
    setPendingSession(session)
    setMoveTarget(session.project_id ?? '')
    setActionError(null)
    void loadUsage('session', session.id)
  }

  async function togglePinned() {
    if (!pendingSession) return
    setActionError(null)
    try {
      await updateSession(pendingSession.id, { pinned: !pendingSession.pinned })
      setPendingSession(null)
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '更新置顶失败'))
    }
  }

  async function moveSession() {
    if (!pendingSession) return
    setActionError(null)
    try {
      await updateSession(pendingSession.id, { project_id: moveTarget || null })
      setPendingSession(null)
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '移动会话失败'))
    }
  }

  async function archiveSession() {
    if (!pendingSession) return
    setActionError(null)
    try {
      await updateSession(pendingSession.id, { archived: true })
      const id = pendingSession.id
      setPendingSession(null)
      onChanged?.()
      onArchived?.(id)
    } catch (err) {
      setActionError(errorMessage(err, '归档会话失败'))
    }
  }

  async function restoreSession(session: SessionSummary) {
    setActionError(null)
    try {
      await updateSession(session.id, { archived: false })
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '恢复会话失败'))
    }
  }

  async function restoreProject(project: Project) {
    setActionError(null)
    try {
      await updateProject(project.id, { archived: false })
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '恢复项目失败'))
    }
  }

  function openRename(session: SessionSummary) {
    setPendingSession(null)
    setRenameError(null)
    setRenameTitle(session.title)
    setPendingRename(session)
  }

  async function handleConfirmRename() {
    if (!pendingRename) return
    const title = renameTitle.trim()
    if (!title) {
      setRenameError('标题不能为空')
      return
    }
    setRenameError(null)
    try {
      await updateSession(pendingRename.id, { title })
      setPendingRename(null)
      onChanged?.()
    } catch (err) {
      setRenameError(errorMessage(err, '重命名失败'))
    }
  }

  /** 行内重命名：失败向上抛，由 InlineRename 回滚并提示。 */
  async function submitSessionRename(session: SessionSummary, title: string) {
    await updateSession(session.id, { title })
    setEditingSessionId(null)
    onChanged?.()
  }

  async function submitProjectRename(project: Project, label: string) {
    await updateProject(project.id, { label })
    setEditingProjectId(null)
    onChanged?.()
  }

  async function togglePinnedFor(session: SessionSummary) {
    setActionError(null)
    try {
      await updateSession(session.id, { pinned: !session.pinned })
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '更新置顶失败'))
    }
  }

  async function archiveSessionFor(session: SessionSummary) {
    setActionError(null)
    try {
      await updateSession(session.id, { archived: true })
      onChanged?.()
      onArchived?.(session.id)
    } catch (err) {
      setActionError(errorMessage(err, '归档会话失败'))
    }
  }

  async function archiveProjectFor(project: Project) {
    setActionError(null)
    try {
      await updateProject(project.id, { archived: true })
      onChanged?.()
    } catch (err) {
      setActionError(errorMessage(err, '归档项目失败'))
    }
  }

  // F2 / 命令面板的“重命名”作用于当前激活会话。
  useEffect(() => {
    const onRename = () => {
      if (activeId) setEditingSessionId(activeId)
    }
    window.addEventListener('cellspatio:rename-active', onRename)
    return () => window.removeEventListener('cellspatio:rename-active', onRename)
  }, [activeId])

  // 桌面端按会话恢复筛选词。
  useEffect(() => {
    if (!isDesktop() || !activeId) return
    setSearch(loadSessionPrefs(activeId).filter)
  }, [activeId])

  function renderSession(session: SessionSummary) {
    return (
      <li key={session.id} className="group flex items-center gap-1">
        {editingSessionId === session.id ? (
          <InlineRename
            value={session.title}
            ariaLabel={`重命名会话 ${session.title}`}
            onSubmit={(title) => submitSessionRename(session, title)}
            onCancel={() => setEditingSessionId(null)}
            className="flex-1"
          />
        ) : (
          <button
            type="button"
            aria-current={session.id === activeId ? 'true' : 'false'}
            title={session.title}
            onClick={() => {
              onSelect(session.id)
              closeMobile()
            }}
            onDoubleClick={() => setEditingSessionId(session.id)}
            onContextMenu={(event) => {
              event.preventDefault()
              setContextMenu({ x: event.clientX, y: event.clientY, session })
            }}
            className={`min-h-11 min-w-0 flex-1 rounded-[4px] px-2 py-1.5 text-left text-[12px] md:min-h-0 ${
              session.id === activeId
                ? 'session-selected bg-accent text-accent-foreground'
                : 'text-muted-foreground hover:bg-muted hover:text-foreground'
            }`}
          >
            <span className="flex items-center gap-1 truncate font-medium">
              {session.pinned && <Pin className="mr-1 inline size-3" aria-hidden="true" />}
              {session.title}
            </span>
            <span className="mt-0.5 block text-[10px] text-muted-foreground">
              {session.message_count} 条记录
            </span>
          </button>
        )}
        <button
          type="button"
          aria-label={`更多 ${session.title}`}
          onClick={() => openSession(session)}
          className="grid size-11 shrink-0 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted md:size-7 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100 focus-visible:opacity-100"
        >
          <MoreHorizontal className="size-4" aria-hidden="true" />
        </button>
        <button
          type="button"
          aria-label={`删除 ${session.title}`}
          onClick={() => {
            setDeleteError(null)
            setPendingDelete(session)
          }}
          className="grid size-11 shrink-0 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted hover:text-destructive md:size-7 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100 focus-visible:opacity-100"
        >
          <Trash2 className="size-4" aria-hidden="true" />
        </button>
      </li>
    )
  }

  const searchMode = Boolean(query)

  const sessionMenuItems: ContextMenuItem[] = contextMenu?.session
    ? [
        {
          id: 'rename',
          label: '重命名',
          icon: <Pencil className="size-3.5" aria-hidden="true" />,
          onSelect: () => setEditingSessionId(contextMenu.session!.id),
        },
        {
          id: 'pin',
          label: contextMenu.session.pinned ? '取消置顶' : '置顶',
          icon: contextMenu.session.pinned ? (
            <PinOff className="size-3.5" aria-hidden="true" />
          ) : (
            <Pin className="size-3.5" aria-hidden="true" />
          ),
          onSelect: () => void togglePinnedFor(contextMenu.session!),
        },
        {
          id: 'archive',
          label: '归档',
          icon: <Archive className="size-3.5" aria-hidden="true" />,
          onSelect: () => void archiveSessionFor(contextMenu.session!),
        },
        {
          id: 'delete',
          label: '删除',
          danger: true,
          icon: <Trash2 className="size-3.5" aria-hidden="true" />,
          onSelect: () => {
            setDeleteError(null)
            setPendingDelete(contextMenu.session!)
          },
        },
      ]
    : []

  const projectMenuItems: ContextMenuItem[] = contextMenu?.project
    ? [
        {
          id: 'rename',
          label: '重命名',
          icon: <Pencil className="size-3.5" aria-hidden="true" />,
          onSelect: () => setEditingProjectId(contextMenu.project!.id),
        },
        {
          id: 'new-session',
          label: '新建会话',
          icon: <Plus className="size-3.5" aria-hidden="true" />,
          onSelect: () => void handleCreate(contextMenu.project!.id),
        },
        {
          id: 'delete',
          label: '归档…',
          icon: <Trash2 className="size-3.5" aria-hidden="true" />,
          onSelect: () => setPendingProjectDelete(contextMenu.project!),
        },
      ]
    : []

  const navigation = (
    <>
      <div className="px-3 pb-2 pt-3">
        <div className="flex items-center justify-between">
          <span className="text-[11px] text-muted-foreground">项目与会话</span>
          <div className="flex items-center gap-0.5">
            <button
              type="button"
              aria-label="新建会话"
              onClick={() => void handleCreate(null)}
              className="grid size-11 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted hover:text-foreground md:size-7"
            >
              <Plus className="size-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="新建项目"
              onClick={() => {
                setActionError(null)
                setNewProjectOpen(true)
              }}
              className="grid size-11 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted hover:text-foreground md:size-7"
            >
              <FolderPlus className="size-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label={showArchived ? '隐藏已归档' : '显示已归档'}
              aria-pressed={showArchived}
              onClick={() => setShowArchived((value) => !value)}
              className="grid size-11 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted hover:text-foreground md:size-7"
            >
              <Archive className="size-4" aria-hidden="true" />
            </button>
          </div>
        </div>
        <label className="mt-2 flex h-11 items-center gap-2 rounded-[4px] border border-border bg-background px-2 focus-within:ring-2 focus-within:ring-ring md:h-7">
          <Search className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          <input
            name="session-search"
            autoComplete="off"
            aria-label="搜索会话"
            placeholder="搜索会话"
            type="search"
            value={search}
            onChange={(event) => {
              const value = event.target.value
              setSearch(value)
              if (isDesktop() && activeId) {
                saveSessionPrefs(activeId, { ...loadSessionPrefs(activeId), filter: value })
              }
            }}
            className="h-full min-w-0 w-full bg-transparent text-[12px] outline-none focus-visible:outline-none"
          />
        </label>
      </div>

      {createError && <p className="px-3 py-2 text-xs text-destructive">{createError}</p>}

      <div
        role="group"
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-3"
        aria-label="会话列表"
      >
        <p className="px-2 pb-1.5 pt-1 text-[10.5px] text-muted-foreground">
          {searchMode ? `搜索结果 ${activeSessions.length}` : `会话记录 ${activeSessions.length}`}
        </p>
        {loading && <p className="px-2 py-1 text-xs text-muted-foreground">加载中…</p>}
        {!loading && activeSessions.length === 0 && activeProjects.length === 0 && (
          <p className="px-2 py-1 text-xs text-muted-foreground">暂无会话</p>
        )}
        {!loading && searchMode && activeSessions.length === 0 && (
          <p role="status" className="px-3 py-4 text-sm text-muted-foreground">
            没有匹配的会话，试试其他关键词。
          </p>
        )}

        {searchMode && (
          <ul className="flex flex-col gap-1">{activeSessions.map(renderSession)}</ul>
        )}

        {!searchMode && pinnedSessions.length > 0 && (
          <section aria-label="置顶会话" className="mb-2">
            <p className="px-3 py-1 text-xs font-medium text-muted-foreground">置顶</p>
            <ul className="flex flex-col gap-1">{pinnedSessions.map(renderSession)}</ul>
          </section>
        )}

        {!searchMode &&
          activeProjects.map((project) => {
            const items = projectSessions(project.id)
            const collapsed = collapsedProjects.has(project.id)
            return (
              <section key={project.id} aria-label={`项目 ${project.label}`} className="mb-2">
                <div
                  className="group flex items-center gap-1"
                  onContextMenu={(event) => {
                    event.preventDefault()
                    setContextMenu({ x: event.clientX, y: event.clientY, project })
                  }}
                >
                  {editingProjectId === project.id ? (
                    <InlineRename
                      value={project.label}
                      ariaLabel={`重命名项目 ${project.label}`}
                      onSubmit={(label) => submitProjectRename(project, label)}
                      onCancel={() => setEditingProjectId(null)}
                      className="flex-1"
                    />
                  ) : (
                    <button
                      type="button"
                      aria-expanded={!collapsed}
                      onClick={() => toggleProject(project.id)}
                      onDoubleClick={() => setEditingProjectId(project.id)}
                      className="flex min-h-7 min-w-0 flex-1 items-center gap-1 rounded-[4px] px-2 text-left text-[12px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <ChevronDown
                        className={cn(
                          'size-4 shrink-0 transition-transform duration-[var(--motion-fast)] ease-[var(--motion-ease)]',
                          collapsed && '-rotate-90',
                        )}
                        aria-hidden="true"
                      />
                      <span className="truncate">{project.label}</span>
                      <span className="ml-auto text-[10px] text-muted-foreground">
                        {project.session_count}
                      </span>
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={`查看项目运行 ${project.label}`}
                    onClick={() => navigate('/runs', `project=${encodeURIComponent(project.id)}`)}
                    className="grid size-7 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted"
                  >
                    <History className="size-4" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    aria-label={`在 ${project.label} 新建会话`}
                    onClick={() => void handleCreate(project.id)}
                    className="grid size-7 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted"
                  >
                    <Plus className="size-4" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    aria-label={`项目操作 ${project.label}`}
                    onClick={() => openProject(project)}
                    className="grid size-7 place-items-center rounded-[4px] text-muted-foreground hover:bg-muted"
                  >
                    <MoreHorizontal className="size-4" aria-hidden="true" />
                  </button>
                </div>
                {items.length > 0 && (
                  <div
                    className={cn(
                      'motion-collapse',
                      collapsed ? 'grid-rows-[0fr]' : 'grid-rows-[1fr]',
                    )}
                    aria-hidden={collapsed}
                    {...(collapsed ? { inert: '' } : {})}
                  >
                    <div>
                      <ul className="ml-3 flex flex-col gap-1 border-l border-border pl-2">
                        {items.map(renderSession)}
                      </ul>
                    </div>
                  </div>
                )}
              </section>
            )
          })}

        {!searchMode && ungroupedSessions.length > 0 && (
          <section aria-label="未归类会话" className="mb-2">
            <p className="px-3 py-1 text-xs font-medium text-muted-foreground">未归类</p>
            <ul className="flex flex-col gap-1">{ungroupedSessions.map(renderSession)}</ul>
          </section>
        )}

        {showArchived && (
          <section aria-label="已归档" className="mb-2">
            <p className="px-3 py-1 text-xs font-medium text-muted-foreground">已归档</p>
            <ul className="flex flex-col gap-1">
              {archivedProjects.map((project) => (
                <li key={project.id} className="flex items-center gap-1">
                  <span className="flex min-h-11 min-w-0 flex-1 items-center gap-1 rounded-lg px-2 text-sm text-muted-foreground">
                    <Archive className="size-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{project.label}</span>
                    <span className="ml-auto text-xs">{project.session_count}</span>
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`恢复项目 ${project.label}`}
                    onClick={() => void restoreProject(project)}
                  >
                    恢复
                  </Button>
                </li>
              ))}
              {archivedSessions.map((session) => (
                <li key={session.id} className="flex items-center gap-1">
                  <button
                    type="button"
                    aria-label={`打开会话 ${session.title}`}
                    onClick={() => {
                      onSelect(session.id)
                      closeMobile()
                    }}
                    className="flex min-h-11 min-w-0 flex-1 items-center rounded-lg px-3 text-left text-sm text-muted-foreground hover:bg-card/60"
                  >
                    <span className="line-clamp-2 break-words">{session.title}</span>
                  </button>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`恢复会话 ${session.title}`}
                    onClick={() => void restoreSession(session)}
                  >
                    恢复
                  </Button>
                </li>
              ))}
              {archivedProjects.length === 0 && archivedSessions.length === 0 && (
                <li className="px-3 py-1 text-xs text-muted-foreground">暂无归档记录</li>
              )}
              {actionError && <li className="px-3 py-1 text-xs text-destructive">{actionError}</li>}
            </ul>
          </section>
        )}
      </div>

      <section className="shrink-0 border-t border-border px-5 py-4 text-xs" aria-label="运行环境状态">
        <details>
          <summary className="cursor-pointer py-2 font-medium text-muted-foreground">运行环境</summary>
          <ul className="mt-3 flex flex-col gap-2">
            <li className="flex items-center gap-2">
              <Dot ok={kbStats.initialized} testId="dot-kb" />
              <span>知识库 {kbStats.initialized ? '已初始化' : '未初始化'}</span>
            </li>
            <li className="flex items-center gap-2">
              <Dot ok={Boolean(env.rscript)} testId="dot-rscript" />
              <span>Rscript {env.rscript ? '可用' : '缺失'}</span>
            </li>
            <li className="flex items-center gap-2">
              <Dot ok={env.kb_ok} testId="dot-kbpath" />
              <span className="min-w-0 break-all" title={env.kb_path}>
                知识库目录 {env.kb_ok ? '存在' : '缺失'}（{env.kb_path}）
              </span>
            </li>
            <li className="flex items-center gap-2">
              <Dot
                ok={['ready', 'starting', 'downloading', 'idle'].includes(env.ollama.state)}
                testId="dot-ollama"
              />
              <span>Ollama {env.ollama.state === 'ready' ? '就绪' : env.ollama.state}</span>
              <span className="ml-auto shrink-0 text-[10px] text-muted-foreground" data-testid="ollama-start-mode">
                {env.ollama_start_mode === 'eager' ? '随程序启动' : '按需唤起'}
              </span>
            </li>
          </ul>
          {env.ollama.state === 'needs_model' && (
            <div data-testid="ollama-needs-model" className="mt-2 space-y-1 break-all text-[color:var(--review)]">
              <p className="font-medium">应用不会自动下载模型</p>
              <p>{env.ollama.detail}</p>
            </div>
          )}
          {kbStats.error && (
            <p className="mt-2 break-all text-muted-foreground">知识库错误：{kbStats.error}</p>
          )}
        </details>
      </section>
    </>
  )

  const deleteDialog = (
    <Dialog
      open={pendingDelete !== null}
      onOpenChange={(open) => {
        if (!open) setPendingDelete(null)
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>确认删除会话</DialogTitle>
          <DialogDescription>
            将删除「{pendingDelete?.title}」及其全部对话记录，删除后不可恢复。
          </DialogDescription>
        </DialogHeader>
        {deleteError && <p className="text-xs text-destructive">{deleteError}</p>}
        <DialogFooter>
          <DialogClose>取消</DialogClose>
          <Button variant="destructive" onClick={handleConfirmDelete}>
            确认删除
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  const projectDeleteDialog = (
    <Dialog
      open={pendingProjectDelete !== null}
      onOpenChange={(open) => {
        if (!open) setPendingProjectDelete(null)
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>确认归档项目</DialogTitle>
          <DialogDescription>
            将归档项目「{pendingProjectDelete?.label}」，其会话入口会从列表移除。
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose>取消</DialogClose>
          <Button
            variant="outline"
            onClick={() => {
              if (pendingProjectDelete) void archiveProjectFor(pendingProjectDelete)
              setPendingProjectDelete(null)
            }}
          >
            确认删除
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  const sessionDialog = (
    <Dialog open={pendingSession !== null} onOpenChange={(open) => !open && setPendingSession(null)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>会话操作</DialogTitle>
          <DialogDescription>{pendingSession?.title}</DialogDescription>
        </DialogHeader>
        <p className="text-xs text-muted-foreground" data-testid="session-usage">
          {usageLine()}
        </p>
        <div className="flex flex-col gap-3">
          <Button
            variant="outline"
            className="justify-start"
            onClick={() => pendingSession && openRename(pendingSession)}
          >
            <Pencil className="size-4" aria-hidden="true" />
            重命名
          </Button>
          <Button variant="outline" className="justify-start" onClick={() => void togglePinned()}>
            {pendingSession?.pinned ? (
              <PinOff className="size-4" aria-hidden="true" />
            ) : (
              <Pin className="size-4" aria-hidden="true" />
            )}
            {pendingSession?.pinned ? '取消置顶' : '置顶'}
          </Button>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            移动到项目
            <select
              aria-label="移动到项目"
              value={moveTarget}
              onChange={(event) => setMoveTarget(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-card px-3 text-sm text-foreground"
            >
              <option value="">未归类</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.label}
                </option>
              ))}
            </select>
          </label>
          <Button variant="outline" className="justify-start" onClick={() => void moveSession()}>
            移动
          </Button>
          <Button variant="outline" className="justify-start" onClick={() => void archiveSession()}>
            <Archive className="size-4" aria-hidden="true" />
            归档会话
          </Button>
          {actionError && <p className="text-xs text-destructive">{actionError}</p>}
        </div>
        <DialogFooter>
          <DialogClose>关闭</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  const projectDialog = (
    <Dialog open={pendingProject !== null} onOpenChange={(open) => !open && setPendingProject(null)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>项目设置</DialogTitle>
          <DialogDescription>{pendingProject?.label}</DialogDescription>
        </DialogHeader>
        <p className="text-xs text-muted-foreground" data-testid="project-usage">
          {usageLine()}
        </p>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            项目名
            <input
              name="project-label"
              autoComplete="off"
              aria-label="项目名"
              value={editLabel}
              onChange={(event) => setEditLabel(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-card px-3 text-sm text-foreground"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            工作目录（可空）
            <input
              name="project-root"
              autoComplete="off"
              aria-label="工作目录"
              value={editRoot}
              onChange={(event) => setEditRoot(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-card px-3 text-sm text-foreground"
            />
          </label>
          <Button variant="outline" className="justify-start" onClick={() => void handleSaveProject()}>
            保存
          </Button>
          <div className="flex flex-col gap-2 border-t border-border pt-3">
            <p className="text-xs font-medium text-foreground">
              研究背景（可选）
              {background && (
                <span className="ml-1 font-normal text-muted-foreground">版本 {background.version}</span>
              )}
            </p>
            <p className="text-xs text-muted-foreground">
              保存在本机项目记录中；发送前可逐轮选择要引用的字段。
            </p>
            {backgroundLoading && <p className="text-xs text-muted-foreground">正在读取…</p>}
            {!backgroundLoading &&
              RESEARCH_FIELDS.map(({ key, label, hint }) => (
                <label key={key} className="flex flex-col gap-1 text-xs text-muted-foreground">
                  {label}
                  <textarea
                    name={`project-background-${key}`}
                    aria-label={label}
                    rows={2}
                    maxLength={2000}
                    placeholder={hint}
                    value={backgroundFields[key] ?? ''}
                    onChange={(event) =>
                      setBackgroundFields((previous) => ({ ...previous, [key]: event.target.value }))
                    }
                    className="min-h-11 resize-y rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground"
                  />
                </label>
              ))}
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                disabled={!background}
                onClick={() => void handleSaveBackground()}
              >
                保存研究背景
              </Button>
              <Button
                variant="outline"
                disabled={!background}
                onClick={() => void handleClearBackground()}
              >
                {confirmClearBackground ? '确认清空' : '清空研究背景'}
              </Button>
            </div>
            {backgroundNotice && <p className="text-xs text-muted-foreground">{backgroundNotice}</p>}
            {backgroundError && <p className="text-xs text-destructive">{backgroundError}</p>}
          </div>
          <Button
            variant="outline"
            className="justify-start"
            onClick={() => pendingProject && void handleCreate(pendingProject.id)}
          >
            <Plus className="size-4" aria-hidden="true" />
            新建会话
          </Button>
          <Button variant="outline" className="justify-start" onClick={() => void handleArchiveProject()}>
            <Archive className="size-4" aria-hidden="true" />
            归档项目
          </Button>
          {actionError && <p className="text-xs text-destructive">{actionError}</p>}
        </div>
        <DialogFooter>
          <DialogClose>关闭</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  const newProjectDialog = (
    <Dialog open={newProjectOpen} onOpenChange={setNewProjectOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>新建项目</DialogTitle>
          <DialogDescription>项目名与可选工作目录；会话随后归入项目。</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            项目名
            <input
              name="new-project-label"
              autoComplete="off"
              aria-label="新项目名"
              value={projectLabel}
              onChange={(event) => setProjectLabel(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-card px-3 text-sm text-foreground"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            工作目录（可空）
            <input
              name="new-project-root"
              autoComplete="off"
              aria-label="新项目工作目录"
              value={projectRoot}
              onChange={(event) => setProjectRoot(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-card px-3 text-sm text-foreground"
            />
          </label>
          {actionError && <p className="text-xs text-destructive">{actionError}</p>}
        </div>
        <DialogFooter>
          <DialogClose>取消</DialogClose>
          <Button onClick={() => void handleCreateProject()}>创建项目</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  const renameDialog = (
    <Dialog
      open={pendingRename !== null}
      onOpenChange={(open) => !open && setPendingRename(null)}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>重命名会话</DialogTitle>
          <DialogDescription>手动命名后，模型不会再用自动标题覆盖它。</DialogDescription>
        </DialogHeader>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          会话标题
          <Input
            name="session-title"
            autoComplete="off"
            aria-label="会话标题"
            value={renameTitle}
            onChange={(event) => setRenameTitle(event.target.value)}
            className="min-h-11 bg-card px-3 text-sm"
          />
        </label>
        {renameError && <p className="text-xs text-destructive">{renameError}</p>}
        <DialogFooter>
          <DialogClose>取消</DialogClose>
          <Button onClick={() => void handleConfirmRename()}>保存标题</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )

  return (
    <>
      {renameDialog}
      {projectDeleteDialog}
      <ContextMenu
        open={contextMenu !== null}
        x={contextMenu?.x ?? 0}
        y={contextMenu?.y ?? 0}
        ariaLabel={contextMenu?.session ? '会话菜单' : '项目菜单'}
        items={contextMenu?.session ? sessionMenuItems : projectMenuItems}
        onClose={() => setContextMenu(null)}
      />
      <aside
        id="pane-projects"
        tabIndex={-1}
        data-collapsed={collapsed}
        aria-hidden={collapsed || undefined}
        {...(collapsed ? { inert: '' } : {})}
        style={collapsed ? { width: 0 } : style}
        className={cn(
          'workspace-sidebar motion-panel hidden w-[17rem] shrink-0 flex-col border-r border-border outline-none md:flex',
          collapsed && 'border-transparent',
        )}
      >
        {navigation}
      </aside>
      <Dialog open={mobileOpen} onOpenChange={handleMobileOpenChange}>
        <div className="workspace-sidebar flex shrink-0 items-center justify-between border-b border-border px-3 py-1 md:hidden">
          <span className="text-[11px] text-muted-foreground">项目与会话</span>
          <DialogTrigger render={<Button variant="ghost" className="min-h-11" />}>
            <Menu aria-hidden="true" />会话
          </DialogTrigger>
        </div>
        <DialogContent
          motion="none"
          className={cn(
            'sidebar-drawer inset-y-0 left-0 top-0 flex h-dvh w-[min(320px,calc(100%-2rem))] max-w-none translate-x-0 translate-y-0 flex-col gap-0 rounded-none bg-muted p-0 sm:max-w-none [&>[data-slot=dialog-close]]:size-11',
            mobileClosing && 'sidebar-drawer-out',
          )}
        >
          <DialogTitle className="sr-only">会话导航</DialogTitle>
          <DialogDescription className="sr-only">选择或新建会话，查看运行环境。</DialogDescription>
          {navigation}
        </DialogContent>
      </Dialog>
      {deleteDialog}
      {sessionDialog}
      {projectDialog}
      {newProjectDialog}
    </>
  )
}
