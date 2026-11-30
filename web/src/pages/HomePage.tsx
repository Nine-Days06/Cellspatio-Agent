import { useEffect, useState } from 'react'
import { ArrowRight, Database, FolderOpen, HardDrive, LogIn, Play, Settings } from 'lucide-react'
import { Button } from '@/components/ui/button'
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
  fetchLlmSettings,
  fetchWorkspace,
  listProjects,
  listSessions,
  logout,
  startNewWorkspace,
} from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { desktopInvoke, isDesktop } from '@/lib/host'
import { LlmSettingsForm } from '@/components/LlmSettingsForm'
import { OnboardingWizard } from '@/components/OnboardingWizard'
import type { LlmSettingsView, WorkspaceInfo } from '@/lib/types'

export function HomePage() {
  const [busy, setBusy] = useState<'trial' | 'workspace' | null>(null)
  const [confirmTrial, setConfirmTrial] = useState<{ persistent: boolean } | null>(null)
  const [error, setError] = useState('')
  const [desktopPaths, setDesktopPaths] = useState<{ dataDir: string; logsDir: string } | null>(null)
  const [runtime, setRuntime] = useState<{
    python: { path: string; present: boolean; version: string | null }
    r: { path: string | null; present: boolean; seurat: string | null }
    requirements: string
  } | null>(null)
  const [desktopNotice, setDesktopNotice] = useState('')
  const [diagnosticNotice, setDiagnosticNotice] = useState('')
  const [llmView, setLlmView] = useState<LlmSettingsView | null>(null)
  const [showLlm, setShowLlm] = useState(false)
  const [showOnboarding, setShowOnboarding] = useState(false)
  const desktop = isDesktop()

  useEffect(() => {
    if (!desktop) return
    void desktopInvoke<{ dataDir: string; logsDir: string }>('desktop_paths')
      .then(setDesktopPaths)
      .catch((err: unknown) => setDesktopNotice(err instanceof Error ? err.message : '无法读取数据目录'))
    void desktopInvoke<typeof runtime>('runtime_report').then(setRuntime).catch(() => {})
    if (desktop) {
      void fetchLlmSettings()
        .then((view) => {
          setLlmView(view)
          if (!view.onboarded) setShowOnboarding(true)
        })
        .catch(() => {})
    }
  }, [desktop])

  async function chooseDataDir() {
    try {
      const selected = await desktopInvoke<string | null>('pick_data_dir')
      if (selected) {
        setDesktopPaths((current) => (current ? { ...current, dataDir: selected } : current))
        setDesktopNotice('数据目录已保存，重启应用后生效。')
      }
    } catch (err) {
      setDesktopNotice(err instanceof Error ? err.message : '无法选择数据目录')
    }
  }

  async function openDir(command: 'open_data_dir' | 'open_logs') {
    try {
      await desktopInvoke(command)
    } catch (err) {
      setDesktopNotice(err instanceof Error ? err.message : '无法打开目录')
    }
  }

  async function copyDiagnostics() {
    try {
      const text = await desktopInvoke<string>('diagnostics')
      await navigator.clipboard.writeText(text)
      setDiagnosticNotice('诊断信息已复制。')
    } catch (err) {
      setDiagnosticNotice(err instanceof Error ? err.message : '无法复制诊断信息')
    }
  }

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
    <main className="home-page relative flex min-h-dvh items-center justify-center overflow-hidden bg-background px-6 py-12 text-foreground">
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">
        <div className="absolute -top-40 right-[-10rem] size-[34rem] rounded-full bg-accent/70 blur-3xl" />
        <div className="absolute -bottom-52 left-[-8rem] size-[30rem] rounded-full bg-muted/80 blur-3xl" />
      </div>

      <section className="relative w-full max-w-3xl">
        <p className="motion-home-step text-xs font-medium tracking-[0.24em] text-primary" data-motion-step="1">CELLSPATIO</p>
        <h1 className="motion-home-step mt-5 max-w-2xl text-4xl leading-tight font-semibold tracking-tight md:text-5xl" data-motion-step="1">
          从单细胞数据到可复核的分析记录
        </h1>
        <p className="motion-home-step mt-5 max-w-xl text-base leading-7 text-muted-foreground" data-motion-step="2">
          CellSpatio 面向单细胞与空间组学，把数据检查、受控分析阶段和证据记录放在同一个工作台里。
          {desktop ? '数据与记录都保存在本机数据目录。' : '试用空间无需注册，24 小时后自动到期。'}
        </p>

        <div className="motion-home-step mt-9 flex flex-wrap gap-3" data-motion-step="3">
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
              <Button size="lg" variant="ghost" onClick={() => setShowLlm(true)}>
                <Settings />
                模型设置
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
            <button type="button" className="ml-1 underline" onClick={() => setShowLlm(true)}>
              现在配置
            </button>
          </p>
        )}

        {desktopPaths && (
          <section className="motion-home-step mt-8 rounded-xl border border-border bg-card/60 p-4 text-xs" data-motion-step="4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <HardDrive className="size-4 text-primary" aria-hidden="true" />
              <span className="font-medium text-foreground">数据目录</span>
              <code className="max-w-full truncate text-muted-foreground" title={desktopPaths.dataDir}>
                {desktopPaths.dataDir}
              </code>
              <Button type="button" size="sm" variant="outline" onClick={() => void chooseDataDir()}>
                选择
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => void openDir('open_data_dir')}>
                打开
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => void openDir('open_logs')}>
                日志
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => void copyDiagnostics()}>
                复制诊断
              </Button>
            </div>
            {desktopNotice && <p className="mt-2 text-muted-foreground">{desktopNotice}</p>}
            {diagnosticNotice && <p className="mt-2 text-muted-foreground">{diagnosticNotice}</p>}
            {runtime?.python.version && (
              <p className="mt-2 text-muted-foreground">
                Python {runtime.python.version} · Seurat {runtime.r.seurat ?? '未安装'}
              </p>
            )}
            {runtime && (!runtime.r.present || !runtime.r.seurat) && (
              <p className="mt-2 text-destructive">
                {runtime.r.present && !runtime.r.seurat
                  ? 'R 中缺少 Seurat；请重新安装应用或修复 R 运行库。'
                  : '未找到 R 运行时；请重新安装应用或设置 R_HOME。'}
                要求：{runtime.requirements}。
              </p>
            )}
          </section>
        )}

        <dl className="motion-home-step mt-12 grid gap-4 text-sm text-muted-foreground sm:grid-cols-3" data-motion-step="4">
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

      <Dialog open={showLlm} onOpenChange={setShowLlm}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>模型设置</DialogTitle>
            <DialogDescription>
              选择供应商与模型并填入 API Key。保存后立即生效，无需重启。
            </DialogDescription>
          </DialogHeader>
          <LlmSettingsForm onSaved={setLlmView} />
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
  )
}
