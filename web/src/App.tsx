import { useCallback, useEffect, useRef, useState } from 'react'
import { navigate, useRoute } from './lib/navigation'
import { desktopHost, desktopInvoke, isDesktop } from './lib/host'
import { fetchKnowledgeSettings, listSessions, updateKnowledgeSettings } from './lib/api'
import { pickResumeSession, readLastSession } from './lib/resume'
import { reportError } from './lib/errorLog'
import { ChatPage } from './pages/ChatPage'
import { CommandPalette } from './components/CommandPalette'
import { GlobalCommands } from './components/GlobalCommands'
import { AppShell, type RailSection } from './components/AppChrome'
import { DesktopStartup } from './pages/DesktopStartup'
import { HomePage } from './pages/HomePage'
import { KnowledgePage } from './pages/KnowledgePage'
import { LoginPage } from './pages/LoginPage'
import { RunsPage } from './pages/RunsPage'
import { SettingsPage } from './pages/SettingsPage'

export default function App() {
  const route = useRoute()
  const [ready, setReady] = useState(() => !desktopHost()?.startup)
  const handleReady = useCallback(() => setReady(true), [])
  const [resuming, setResuming] = useState(
    () => Boolean(window.__TAURI__) && window.location.pathname === '/',
  )
  const resumeChecked = useRef(false)
  useEffect(() => {
    if (!ready || resumeChecked.current) return
    resumeChecked.current = true
    // 桌面端直接续上一次会话；会话已删除/归档时留在工作台。
    const saved = readLastSession()
    if (!window.__TAURI__ || window.location.pathname !== '/' || !saved) {
      setResuming(false)
      return
    }
    void listSessions(true)
      .then(({ sessions }) => {
        if (pickResumeSession(sessions, saved)) navigate('/workspace')
      })
      .catch(() => undefined)
      .finally(() => setResuming(false))
  }, [ready])
  useEffect(() => {
    const onRejection = (event: PromiseRejectionEvent) =>
      reportError(event.reason instanceof Error ? event.reason.message : event.reason)
    window.addEventListener('unhandledrejection', onRejection)
    return () => {
      window.removeEventListener('unhandledrejection', onRejection)
    }
  }, [])
  useEffect(() => {
    let dispose: (() => void) | undefined
    void window.__TAURI__?.event
      ?.listen<string[]>('cellspatio://drop', (event) => {
        window.dispatchEvent(new CustomEvent('cellspatio:drop', { detail: event.payload }))
      })
      .then((unlisten) => {
        dispose = unlisten
      })
    return () => dispose?.()
  }, [])
  useEffect(() => {
    if (!ready || !desktopHost()?.startup) return
    let cancelled = false
    const timer = window.setInterval(() => {
      void desktopInvoke<{ running: boolean }>('sidecar_status')
        .then((status) => {
          if (!cancelled && !status.running) setReady(false)
        })
        .catch(() => undefined)
    }, 5000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [ready])
  useEffect(() => {
    if (!ready || !desktopHost()) return
    void desktopInvoke<string | null>('load_knowledge_token').then(async (token) => {
      if (!token) return
      const settings = await fetchKnowledgeSettings()
      if (!settings.has_token) {
        await updateKnowledgeSettings({
          backend: settings.backend === 'server' ? 'local' : settings.backend,
          remote_url: settings.remote_url,
          token,
        })
      }
    }).catch(() => undefined)
  }, [ready])
  if (!ready) return <DesktopStartup onReady={handleReady} />
  if (resuming) {
    return (
      <div role="status" className="grid h-dvh place-items-center bg-background text-sm text-muted-foreground">
        正在恢复上次会话…
      </div>
    )
  }
  const desktop = isDesktop()
  const page =
    route === '/login' && !desktop
      ? <LoginPage />
      : route === '/workspace' || (route === '/' && desktop)
        ? <ChatPage />
        : route === '/knowledge'
          ? <KnowledgePage />
          : route === '/runs'
            ? <RunsPage />
          : route === '/settings'
            ? <SettingsPage />
            : desktop
              ? <ChatPage />
              : <HomePage />
  // 所有主路由共用常驻外壳：外壳在页面 key 之外，切页时不重建。
  const useShell =
    route === '/' ||
    route === '/workspace' ||
    route === '/runs' ||
    route === '/knowledge' ||
    route === '/settings'
  const shellActive: RailSection | undefined =
    route === '/workspace' || (route === '/' && desktop)
      ? 'workspace'
      : route === '/runs'
        ? 'runs'
      : route === '/knowledge'
        ? 'knowledge'
        : route === '/settings'
          ? 'settings'
          : undefined
  const content = (
    <div key={route} className="flex min-h-0 min-w-0 flex-1 flex-col">
      {page}
    </div>
  )
  return (
    <>
      {useShell ? (
        <AppShell active={shellActive} showFooter={route !== '/workspace' && !(route === '/' && desktop)}>
          {content}
        </AppShell>
      ) : (
        <div key={route}>{page}</div>
      )}
      <CommandPalette />
      <GlobalCommands />
    </>
  )
}
