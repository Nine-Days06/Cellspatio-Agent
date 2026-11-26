import { useCallback, useEffect, useState } from 'react'
import { useRoute } from './lib/navigation'
import { desktopHost, desktopInvoke } from './lib/host'
import { ChatPage } from './pages/ChatPage'
import { DesktopStartup } from './pages/DesktopStartup'
import { HomePage } from './pages/HomePage'
import { LoginPage } from './pages/LoginPage'

export default function App() {
  const route = useRoute()
  const [ready, setReady] = useState(() => !desktopHost()?.startup)
  const handleReady = useCallback(() => setReady(true), [])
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
  if (!ready) return <DesktopStartup onReady={handleReady} />
  const page = route === '/login' ? <LoginPage /> : route === '/workspace' ? <ChatPage /> : <HomePage />
  // 以路径为 key：只播进入动画，不做退出动画，避免延迟真实导航。
  return (
    <div key={route} className="motion-page">
      {page}
    </div>
  )
}
