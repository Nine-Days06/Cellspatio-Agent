import { useEffect, useState } from 'react'
import { HardDrive, Palette, SlidersHorizontal, BookOpen } from 'lucide-react'
import { AppFooter, AppRail, AppTitleBar } from '@/components/AppChrome'
import { KnowledgeConnectionCard } from '@/components/KnowledgeConnectionCard'
import { LlmSettingsForm } from '@/components/LlmSettingsForm'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { desktopInvoke, isDesktop } from '@/lib/host'

/** 统一设置：主题、数据目录、模型与知识连接。 */
export function SettingsPage() {
  const desktop = isDesktop()
  const [paths, setPaths] = useState<{ dataDir: string; logsDir: string } | null>(null)
  const [runtime, setRuntime] = useState<{
    python: { version: string | null }
    r: { present: boolean; seurat: string | null }
    requirements: string
  } | null>(null)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!desktop) return
    void desktopInvoke<{ dataDir: string; logsDir: string }>('desktop_paths')
      .then(setPaths)
      .catch((err: unknown) => setNotice(err instanceof Error ? err.message : '无法读取数据目录'))
    void desktopInvoke<typeof runtime>('runtime_report').then(setRuntime).catch(() => {})
  }, [desktop])

  async function chooseDataDir(): Promise<void> {
    try {
      const selected = await desktopInvoke<string | null>('pick_data_dir')
      if (selected) {
        setPaths((current) => (current ? { ...current, dataDir: selected } : current))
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

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
      <AppTitleBar />
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <AppRail active="settings" />
        <main className="min-w-0 flex-1 overflow-y-auto px-4 py-6 md:px-8">
          <div className="mx-auto max-w-3xl space-y-4">
            <header>
              <p className="text-[11px] text-muted-foreground">CELLSPATIO · 设置</p>
              <h1 className="mt-1 text-xl font-semibold tracking-tight">设置</h1>
            </header>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Palette className="size-4" aria-hidden="true" />
                  外观
                </CardTitle>
              </CardHeader>
              <CardContent className="flex items-center justify-between gap-4">
                <p className="text-xs text-muted-foreground">浅色、深色或跟随系统；立即生效。</p>
                <ThemeToggle />
              </CardContent>
            </Card>

            {desktop && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <HardDrive className="size-4" aria-hidden="true" />
                    数据与运行时
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  {paths ? (
                    <>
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
                      </div>
                      {runtime?.python.version && (
                        <p className="text-muted-foreground">
                          Python {runtime.python.version} · Seurat {runtime.r.seurat ?? '未安装'}
                        </p>
                      )}
                      {runtime && (!runtime.r.present || !runtime.r.seurat) && (
                        <p className="text-destructive">
                          {runtime.r.present
                            ? '已找到 R，但读取不到 Seurat 版本；请确认安装包完整，或查看日志。'
                            : '未找到 R 运行时；请重新安装应用或设置 R_HOME。'}
                          要求：{runtime.requirements}。
                        </p>
                      )}
                    </>
                  ) : (
                    <p className="text-muted-foreground">正在读取数据目录…</p>
                  )}
                  {notice && <p role="status" className="text-muted-foreground">{notice}</p>}
                </CardContent>
              </Card>
            )}

            {desktop ? (
              <>
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2 text-sm">
                      <SlidersHorizontal className="size-4" aria-hidden="true" />
                      模型
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    <LlmSettingsForm />
                  </CardContent>
                </Card>

                <div className="flex items-center gap-2 pt-2 text-[11px] text-muted-foreground">
                  <BookOpen className="size-3.5" aria-hidden="true" />
                  知识连接
                </div>
                <KnowledgeConnectionCard />
              </>
            ) : (
              <p className="text-xs text-muted-foreground">
                模型与知识连接由服务端管理员配置；这里只保留外观设置。
              </p>
            )}
          </div>
        </main>
      </div>
      <AppFooter />
    </div>
  )
}
