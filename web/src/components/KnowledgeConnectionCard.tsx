import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchKnowledgeSettings,
  testKnowledgeRemote,
  updateKnowledgeSettings,
} from '@/lib/api'
import { desktopInvoke, isDesktop } from '@/lib/host'
import type { KnowledgeSettingsView } from '@/lib/types'

type Backend = 'local' | 'remote' | 'off'

/** 知识后端连接设置；知识库页与设置中心共用同一份状态与请求逻辑。 */
export function KnowledgeConnectionCard() {
  const [settings, setSettings] = useState<KnowledgeSettingsView | null>(null)
  const [backend, setBackend] = useState<Backend>('local')
  const [remoteUrl, setRemoteUrl] = useState('')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const desktop = isDesktop()

  useEffect(() => {
    void (async () => {
      try {
        const current = await fetchKnowledgeSettings()
        setSettings(current)
        setBackend(current.backend === 'server' ? 'local' : current.backend)
        setRemoteUrl(current.remote_url)
      } catch (err) {
        setError(err instanceof Error ? err.message : '无法读取知识设置')
      }
    })()
  }, [])

  async function saveSettings(): Promise<void> {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (desktop && token.trim()) {
        await desktopInvoke('save_knowledge_token', { token: token.trim() })
      }
      const payload: Parameters<typeof updateKnowledgeSettings>[0] = {
        backend,
        remote_url: remoteUrl.trim(),
      }
      if (token.trim()) payload.token = token.trim()
      setSettings(await updateKnowledgeSettings(payload))
      setNotice('设置已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存设置失败')
    } finally {
      setBusy(false)
    }
  }

  async function testConnection(): Promise<void> {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await testKnowledgeRemote(remoteUrl.trim(), token.trim())
      if (result.ok) setNotice(result.message)
      else setError(`${result.message}（${result.reason ?? 'unknown'}）`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '测试连接失败')
    } finally {
      setBusy(false)
    }
  }

  async function clearToken(): Promise<void> {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (desktop) await desktopInvoke('clear_knowledge_token')
      setSettings(
        await updateKnowledgeSettings({
          backend,
          remote_url: remoteUrl.trim(),
          token: '',
        }),
      )
      setToken('')
      setNotice('知识令牌已清除')
    } catch (err) {
      setError(err instanceof Error ? err.message : '清除令牌失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>知识后端</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-2">
          {(['local', 'remote', 'off'] as const).map((value) => (
            <Button
              key={value}
              variant={backend === value ? 'default' : 'outline'}
              onClick={() => setBackend(value)}
            >
              {value === 'local' ? '本地资料库' : value === 'remote' ? '服务器文献库' : '关闭'}
            </Button>
          ))}
        </div>
        {backend === 'remote' && (
          <div className="grid gap-3 md:grid-cols-2">
            <label className="space-y-1 text-sm">
              <span>服务器地址</span>
              <input
                name="knowledge-remote-url"
                autoComplete="url"
                inputMode="url"
                className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
                value={remoteUrl}
                onChange={(event) => setRemoteUrl(event.target.value)}
                placeholder="https://example.com"
              />
            </label>
            <label className="space-y-1 text-sm">
              <span>知识令牌</span>
              <input
                name="knowledge-token"
                autoComplete="new-password"
                className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
                type="password"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                placeholder={settings?.has_token ? '已保存在系统凭据库' : 'kb_…'}
              />
            </label>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void saveSettings()} disabled={busy}>
            保存设置
          </Button>
          {backend === 'remote' && (
            <Button variant="outline" onClick={() => void testConnection()} disabled={busy}>
              测试连接
            </Button>
          )}
          {desktop && settings?.has_token && (
            <Button variant="outline" onClick={() => void clearToken()} disabled={busy}>
              清除令牌
            </Button>
          )}
        </div>
        {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
        {notice && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
        <p className="text-xs text-muted-foreground">
          远程只查询服务器共享文献库，不发送本地文档、文件名、路径或令牌以外的内容。
        </p>
      </CardContent>
    </Card>
  )
}
