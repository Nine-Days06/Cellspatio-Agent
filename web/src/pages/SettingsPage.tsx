import { useEffect, useState } from 'react'
import { KnowledgeConnectionCard } from '@/components/KnowledgeConnectionCard'
import { LlmSettingsForm } from '@/components/LlmSettingsForm'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { desktopInvoke, isDesktop } from '@/lib/host'
import { useRememberScroll } from '@/lib/routeState'

type DesktopPaths = { dataDir: string; logsDir: string }
type RuntimeReport = {
  python: { version: string | null }
  r: { present: boolean; seurat: string | null }
  requirements: string
}

// 模块级缓存：切回设置页时复用已读取的数据，避免重复 IPC；超过 TTL 后重新读取。
const CACHE_TTL_MS = 60_000
let pathsCache: DesktopPaths | null = null
let pathsCacheAt = 0
let runtimeCache: RuntimeReport | null = null
let runtimeCacheAt = 0

/** 统一设置：主题、数据目录、模型与知识连接。 */
export function SettingsPage() {
  const desktop = isDesktop()
  const [paths, setPaths] = useState<DesktopPaths | null>(pathsCache)
  const [runtime, setRuntime] = useState<RuntimeReport | null>(runtimeCache)
  const [notice, setNotice] = useState('')
  const scrollRef = useRememberScroll<HTMLElement>('/settings')

  useEffect(() => {
    if (!desktop) return
    if (!pathsCache || Date.now() - pathsCacheAt > CACHE_TTL_MS) {
      void desktopInvoke<DesktopPaths>('desktop_paths')
        .then((next) => {
          pathsCache = next
          pathsCacheAt = Date.now()
          setPaths(next)
        })
        .catch((err: unknown) => setNotice(err instanceof Error ? err.message : '无法读取数据目录'))
    }
    if (!runtimeCache || Date.now() - runtimeCacheAt > CACHE_TTL_MS) {
      void desktopInvoke<RuntimeReport>('runtime_report')
        .then((next) => {
          runtimeCache = next
          runtimeCacheAt = Date.now()
          setRuntime(next)
        })
        .catch(() => {})
    }
  }, [desktop])

  async function chooseDataDir(): Promise<void> {
    try {
      const selected = await desktopInvoke<string | null>('pick_data_dir')
      if (selected && paths) {
        const next = { ...paths, dataDir: selected }
        pathsCache = next
        pathsCacheAt = Date.now()
        setPaths(next)
        setNotice('数据目录已保存，重启应用后生效。')
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '无法选择数据目录')
    }
  }

  async function openDir(command: 'open_data_dir' | 'open_logs'): Promise<void> {
    try {
      await desktopInvoke(command)
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '无法打开目录')
    }
  }

  async function copyDiagnostics(): Promise<void> {
    try {
      await navigator.clipboard.writeText(await desktopInvoke<string>('diagnostics'))
      setNotice('诊断信息已复制。')
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '无法复制诊断信息')
    }
  }

  const sections = desktop
    ? [
        { id: 'settings-appearance', label: '外观' },
        { id: 'settings-runtime', label: '数据与运行时' },
        { id: 'settings-model', label: '模型' },
        { id: 'settings-knowledge', label: '知识连接' },
      ]
    : [{ id: 'settings-appearance', label: '外观' }]

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background text-foreground">
      <main ref={scrollRef} className="min-w-0 flex-1 overflow-y-auto px-4 py-6 md:px-8">
          <header className="mb-6">
            <p className="text-[11px] text-muted-foreground">CellSpatio</p>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">设置</h1>
          </header>
          <div className="flex flex-col gap-8 md:flex-row">
            <div role="group" aria-label="设置分区" className="flex shrink-0 gap-1 overflow-x-auto md:w-44 md:flex-col">
              {sections.map((section) => (
                <button
                  key={section.id}
                  type="button"
                  onClick={() =>
                    document.getElementById(section.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
                  }
                  className="shrink-0 rounded px-3 py-2 text-left text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  {section.label}
                </button>
              ))}
            </div>

            <div className="max-w-xl min-w-0 flex-1 space-y-10">
              <section id="settings-appearance" className="space-y-3">
                <h2 className="text-sm font-semibold">外观</h2>
                <div className="flex items-center justify-between gap-4 border-b border-border pb-4">
                  <p className="text-xs text-muted-foreground">浅色、深色或跟随系统；立即生效。</p>
                  <ThemeToggle />
                </div>
              </section>

              {desktop && (
                <section id="settings-runtime" className="space-y-3">
                  <h2 className="text-sm font-semibold">数据与运行时</h2>
                  {paths ? (
                    <div className="space-y-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <code
                          className="min-w-0 flex-1 truncate rounded border border-border bg-muted px-2 py-1"
                          title={paths.dataDir}
                        >
                          {paths.dataDir}
                        </code>
                        <Button size="sm" variant="outline" onClick={() => void chooseDataDir()}>
                          选择
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void openDir('open_data_dir')}>
                          打开
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void openDir('open_logs')}>
                          日志
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void copyDiagnostics()}>
                          复制诊断
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void desktopInvoke('check_updates').catch(() => undefined)}
                        >
                          检查更新
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void desktopInvoke('show_about').catch(() => undefined)}
                        >
                          关于
                        </Button>
                      </div>
                      {runtime?.python.version && (
                        <dl className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
                          <div className="flex gap-1">
                            <dt className="font-medium text-foreground">Python</dt>
                            <dd>{runtime.python.version}</dd>
                          </div>
                          <div className="flex gap-1">
                            <dt className="font-medium text-foreground">Seurat</dt>
                            <dd>{runtime.r.seurat ?? '未安装'}</dd>
                          </div>
                        </dl>
                      )}
                      {runtime && (!runtime.r.present || !runtime.r.seurat) && (
                        <p className="text-destructive">
                          {runtime.r.present
                            ? '已找到 R，但读取不到 Seurat 版本；请确认安装包完整，或查看日志。'
                            : '未找到 R 运行时；请重新安装应用或设置 R_HOME。'}
                          要求：{runtime.requirements}。
                        </p>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">正在读取数据目录…</p>
                  )}
                  {notice && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
                </section>
              )}

              {desktop ? (
                <>
                  <section id="settings-model" className="space-y-3">
                    <h2 className="text-sm font-semibold">模型</h2>
                    <LlmSettingsForm />
                  </section>
                  <section id="settings-knowledge" className="space-y-3">
                    <h2 className="text-sm font-semibold">知识连接</h2>
                    <KnowledgeConnectionCard />
                  </section>
                </>
              ) : (
                <p className="text-xs text-muted-foreground">
                  模型与知识连接由服务端管理员配置；这里只保留外观设置。
                </p>
              )}
            </div>
          </div>
      </main>
    </div>
  )
}
