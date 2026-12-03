import { useCallback, useEffect, useState } from 'react'
import { requestResponse } from '@/lib/http'
import { desktopInvoke } from '@/lib/host'
import { AppTitleBar } from '@/components/AppChrome'

interface SidecarStatus {
  running: boolean
  log_path: string
  last_error: string | null
  log_tail: string[]
}

const POLL_MS = 300
const TIMEOUT_MS = 90_000

export function DesktopStartup({ onReady }: { onReady: () => void }) {
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')
  const [logs, setLogs] = useState<string[]>([])

  const retry = useCallback(async () => {
    setError('')
    setLogs([])
    setAttempt((value) => value + 1)
    await desktopInvoke('restart_sidecar').catch(() => undefined)
  }, [])

  useEffect(() => {
    let cancelled = false
    let timer = 0
    const deadline = Date.now() + TIMEOUT_MS

    const poll = async () => {
      if (cancelled) return
      try {
        await requestResponse('/health')
        onReady()
        return
      } catch {
        // sidecar 尚未监听；继续轮询。
      }
      try {
        const status = await desktopInvoke<SidecarStatus>('sidecar_status')
        if (status && !status.running && status.last_error) {
          setError(status.last_error)
          setLogs(status.log_tail)
          return
        }
      } catch {
        // 非 Tauri 环境（测试）忽略。
      }
      if (Date.now() >= deadline) {
        setError('等待本地服务超时')
        return
      }
      timer = window.setTimeout(poll, POLL_MS)
    }

    void poll()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [attempt, onReady])

  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <AppTitleBar state="正在启动" />
      <main className="flex flex-1 items-center justify-center p-6">
      <section className="w-full max-w-xl rounded-xl border border-border bg-card p-8 shadow-sm">
        <p className="text-[11px] text-muted-foreground">CellSpatio</p>
        <h1 className="mt-3 text-2xl font-semibold">正在启动本地分析服务</h1>
        {error ? (
          <>
            <p className="mt-4 text-sm text-destructive">{error}</p>
            {logs.length > 0 && (
              <pre className="mt-4 max-h-48 overflow-auto rounded-lg bg-muted p-3 text-xs">
                {logs.join('\n')}
              </pre>
            )}
            <button
              type="button"
              onClick={() => void retry()}
              className="mt-6 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground"
            >
              重试启动
            </button>
            <button
              type="button"
              onClick={() => void desktopInvoke('open_logs').catch(() => undefined)}
              className="mt-2 ml-2 rounded-lg border border-border px-4 py-2 text-sm"
            >
              查看日志
            </button>
          </>
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">
            首次启动需要加载 Python 与 R 运行时，请稍候。
          </p>
        )}
      </section>
      </main>
    </div>
  )
}
