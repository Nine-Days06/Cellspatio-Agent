import { useEffect, useState } from 'react'
import { ArrowRight, Database, FolderOpen, LogIn, Play, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { AppFooter, WindowControls } from '@/components/AppChrome'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  ApiError,
  createSession,
  fetchLlmSettings,
  fetchWorkspace,
  listProjects,
  listSessions,
  logout,
  startNewWorkspace,
  uploadInput,
} from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { isDesktop } from '@/lib/host'
import { useFileDrop } from '@/lib/useFileDrop'
import { DropOverlay } from '@/components/DropOverlay'
import { OnboardingWizard } from '@/components/OnboardingWizard'
import type { LlmSettingsView, Project, SessionSummary, WorkspaceInfo } from '@/lib/types'

export function HomePage() {
  const [busy, setBusy] = useState<'trial' | 'workspace' | null>(null)
  const [confirmTrial, setConfirmTrial] = useState<{ persistent: boolean } | null>(null)
  const [error, setError] = useState('')
  const [llmView, setLlmView] = useState<LlmSettingsView | null>(null)
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [recentProjects, setRecentProjects] = useState<Project[]>([])
  const [recentSessions, setRecentSessions] = useState<SessionSummary[]>([])
  const desktop = isDesktop()
  const fileDrop = useFileDrop({
    accept: (file) => /\.(csv|zip)$/i.test(file.name),
    onFiles: async (files) => {
      try {
        const { session } = await createSession(undefined, undefined)
        await uploadInput(session.id, files[0])
        navigate('/workspace', `session=${encodeURIComponent(session.id)}`)
      } catch (err) {
        setError(err instanceof Error ? err.message : '导入失败')
      }
    },
    rejectMessage: (file) => `只支持 CSV 或 ZIP 文件：${file.name}`,
  })

  useEffect(() => {
    void Promise.all([listProjects(true), listSessions(true)])
      .then(([projects, sessions]) => {
        setRecentProjects(
          projects.projects.filter((project) => !project.archived_at).slice(0, 4),
        )
        setRecentSessions(
          sessions.sessions.filter((session) => !session.archived_at).slice(0, 4),
        )
      })
      .catch(() => undefined)
    if (desktop) {
      void fetchLlmSettings()
        .then((view) => {
          setLlmView(view)
          if (!view.onboarded) setShowOnboarding(true)
        })
        .catch(() => {})
    }
  }, [desktop])

  async function currentWorkspace(): Promise<WorkspaceInfo | null> {
    try {
      return (await fetchWorkspace()).workspace
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) return null
      throw err
    }
  }

  async function openNewTrial(persistent: boolean) {
    if (persistent) await logout()
    await startNewWorkspace()
    navigate('/workspace')
  }

  async function handleTrial() {
    setError('')
    setBusy('trial')
    try {
      const workspace = await currentWorkspace()
      if (workspace?.kind === 'ephemeral') {
        const [sessions, projects] = await Promise.all([
          listSessions(true),
          listProjects(true),
        ])
        if (sessions.sessions.length > 0 || projects.projects.length > 0) {
          setConfirmTrial({ persistent: false })
          return
        }
      }
      await openNewTrial(workspace?.kind === 'persistent')
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法创建试用空间')
    } finally {
      setBusy(null)
    }
  }

  async function handleWorkspace() {
    setError('')
    setBusy('workspace')
    try {
      const workspace = await currentWorkspace()
      if (workspace?.id) navigate('/workspace')
      else await openNewTrial(workspace?.kind === 'persistent')
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法进入工作区')
    } finally {
      setBusy(null)
    }
  }

  async function confirmNewTrial() {
    const pending = confirmTrial
    setConfirmTrial(null)
    setBusy('trial')
    try {
      await openNewTrial(pending?.persistent ?? false)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法创建试用空间')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div
      className="relative flex min-h-dvh flex-col bg-background text-foreground"
      {...fileDrop.handlers}
    >
    <header
      data-tauri-drag-region="deep"
      className="flex items-center justify-between border-b border-border px-6 py-3"
    >
      <span className="text-sm font-semibold">CellSpatio</span>
      <nav aria-label="主导航" className="flex items-center gap-1 text-sm">
        <button
          type="button"
          aria-label="导航：工作台"
          onClick={() => navigate('/workspace')}
          className="rounded px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          工作台
        </button>
        <button
          type="button"
          aria-label="导航：本地知识库"
          onClick={() => navigate('/knowledge')}
          className="rounded px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          本地知识库
        </button>
        <button
          type="button"
          aria-label="导航：设置"
          onClick={() => navigate('/settings')}
          className="rounded px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          设置
        </button>
      </nav>
      {desktop && <WindowControls />}
    </header>
    <DropOverlay active={fileDrop.dragActive} />
    {fileDrop.message && (
      <div role="alert" className="border-b border-[color:var(--review)] bg-card px-6 py-1.5 text-xs">
        {fileDrop.message}
      </div>
    )}
    <main className="home-page relative flex flex-1 items-start justify-start overflow-hidden px-6 py-12 md:px-10">
      <section className="relative w-full max-w-3xl">
        <p className="text-[11px] text-muted-foreground">单细胞与空间组学工作台</p>
        <h1 className="mt-2 max-w-2xl text-2xl leading-tight font-semibold tracking-tight">
          继续你的分析
        </h1>
        <p className="mt-3 max-w-xl text-sm leading-6 text-muted-foreground">
          数据检查、受控分析阶段与证据记录都在同一个工作台里。
          {desktop ? '数据与记录都保存在本机数据目录。' : '试用空间无需注册，24 小时后自动到期。'}
        </p>

        <div className="mt-9 flex flex-wrap gap-3">
          {desktop ? (
            <>
              <Button size="lg" onClick={() => navigate('/workspace')}>
                <Play />
                开始使用
              </Button>
              <Button size="lg" variant="ghost" onClick={() => navigate('/knowledge')}>
                <Database />
                本地知识库
              </Button>
              <Button size="lg" variant="ghost" onClick={() => navigate('/settings')}>
                <SlidersHorizontal />
                设置
              </Button>
            </>
          ) : (
            <>
              <Button size="lg" onClick={() => navigate('/login')}>
                <LogIn />
                登录
              </Button>
              <Button size="lg" variant="outline" disabled={busy !== null} onClick={() => void handleTrial()}>
                <Play />
                {busy === 'trial' ? '正在创建…' : '试用'}
              </Button>
              <Button size="lg" variant="ghost" disabled={busy !== null} onClick={() => void handleWorkspace()}>
                <FolderOpen />
                {busy === 'workspace' ? '正在打开…' : '工作区'}
                <ArrowRight />
              </Button>
            </>
          )}
        </div>

        {error && (
          <p role="alert" className="mt-4 text-sm text-destructive">
            {error}
          </p>
        )}

        {desktop && llmView && !llmView.configured && (
          <p role="alert" className="mt-4 text-sm text-destructive">
            还没有可用的模型配置，回答会降级为关键词匹配。
            <button type="button" className="ml-1 underline" onClick={() => navigate('/settings')}>
              前往设置
            </button>
          </p>
        )}

        <section aria-label="最近打开" className="mt-8 grid gap-5 border-t border-border pt-6 sm:grid-cols-2">
            <div>
              <h2 className="text-[11px] font-medium text-muted-foreground">最近项目</h2>
              {recentProjects.length === 0 ? (
                <p className="mt-2 text-xs text-muted-foreground">还没有项目。</p>
              ) : (
                <ul className="mt-2 space-y-1">
                  {recentProjects.map((project) => (
                    <li key={project.id}>
                      <button
                        type="button"
                        className="w-full truncate rounded px-2 py-1 text-left text-xs hover:bg-muted"
                        onClick={() =>
                          navigate('/workspace', `project=${encodeURIComponent(project.id)}`)
                        }
                      >
                        {project.label}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <h2 className="text-[11px] font-medium text-muted-foreground">最近会话</h2>
              {recentSessions.length === 0 ? (
                <p className="mt-2 text-xs text-muted-foreground">还没有会话。</p>
              ) : (
                <ul className="mt-2 space-y-1">
                  {recentSessions.map((session) => (
                    <li key={session.id}>
                      <button
                        type="button"
                        className="w-full truncate rounded px-2 py-1 text-left text-xs hover:bg-muted"
                        onClick={() =>
                          navigate('/workspace', `session=${encodeURIComponent(session.id)}`)
                        }
                      >
                        {session.title}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
        </section>

        {recentProjects.length === 0 && recentSessions.length === 0 && (
          <p className="mt-4 text-xs text-muted-foreground">
            还没有项目或会话。点上方「开始使用」新建会话，或在工作台里新建/导入项目。
          </p>
        )}

        <dl className="mt-8 grid gap-4 border-t border-border pt-6 text-xs text-muted-foreground sm:grid-cols-3">
          <div>
            <dt className="font-medium text-foreground">受控阶段</dt>
            <dd className="mt-1 leading-6">QC、PCA、聚类与 marker 逐阶段审阅。</dd>
          </div>
          <div>
            <dt className="font-medium text-foreground">独立空间</dt>
            <dd className="mt-1 leading-6">
              {desktop ? '会话与项目都保存在这台电脑。' : '会话与项目按工作区隔离，互不可见。'}
            </dd>
          </div>
          <div>
            <dt className="font-medium text-foreground">证据记录</dt>
            <dd className="mt-1 leading-6">分析输入与结果绑定，保留可核验线索。</dd>
          </div>
        </dl>
      </section>

      <Dialog open={confirmTrial !== null} onOpenChange={(open) => !open && setConfirmTrial(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>放弃当前临时数据？</DialogTitle>
            <DialogDescription>
              试用会新建一个临时工作区。当前临时空间里的会话和项目不会迁移，且无法恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmTrial(null)}>
              保留当前空间
            </Button>
            <Button onClick={() => void confirmNewTrial()}>放弃并新建</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {desktop && (
        <OnboardingWizard
          open={showOnboarding}
          onClose={() => {
            setShowOnboarding(false)
            void fetchLlmSettings().then(setLlmView).catch(() => {})
          }}
        />
      )}
    </main>
    <AppFooter />
    </div>
  )
}
