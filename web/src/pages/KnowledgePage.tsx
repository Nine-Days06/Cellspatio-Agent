import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Database, RefreshCw, Trash2, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  clearKnowledgeLibrary,
  deleteKnowledgeDocument,
  fetchKnowledgeLibrary,
  fetchKnowledgeSettings,
  importKnowledgeDocument,
  listProjects,
  retryKnowledgeDocument,
  testKnowledgeRemote,
  updateKnowledgeSettings,
} from '@/lib/api'
import { desktopInvoke, isDesktop } from '@/lib/host'
import { navigate } from '@/lib/navigation'
import type {
  KnowledgeDocument,
  KnowledgeLibraryView,
  KnowledgeSettingsView,
  Project,
} from '@/lib/types'

type Backend = 'local' | 'remote' | 'off'

const bytesText = (value: number) => {
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

export function KnowledgePage() {
  const [library, setLibrary] = useState<KnowledgeLibraryView | null>(null)
  const [projectOptions, setProjectOptions] = useState<Project[]>([])
  const [settings, setSettings] = useState<KnowledgeSettingsView | null>(null)
  const [backend, setBackend] = useState<Backend>('local')
  const [remoteUrl, setRemoteUrl] = useState('')
  const [token, setToken] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [projectFilter, setProjectFilter] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
  const desktop = isDesktop()
  const projects = Array.from(
    new Set([
      ...projectOptions.map((project) => project.id),
      ...(library?.documents ?? []).map((document) => document.project_id).filter(Boolean),
    ]),
  ) as string[]
  const documents = (library?.documents ?? []).filter(
    (document) => !projectFilter || document.project_id === projectFilter,
  )

  useEffect(() => {
    void refresh()
    void loadSettings()
  }, [])

  async function refresh() {
    try {
      const [nextLibrary, nextProjects] = await Promise.all([
        fetchKnowledgeLibrary(),
        listProjects(),
      ])
      setLibrary(nextLibrary)
      setProjectOptions(nextProjects.projects)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取本地知识库')
    }
  }

  async function loadSettings() {
    try {
      const current = await fetchKnowledgeSettings()
      setSettings(current)
      setBackend(current.backend === 'server' ? 'local' : current.backend)
      setRemoteUrl(current.remote_url)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取知识设置')
    }
  }

  async function importFiles(files: FileList | null) {
    if (!files?.length) return
    setBusy(true)
    setError('')
    try {
      for (const file of Array.from(files)) {
        await importKnowledgeDocument(file, projectFilter || null)
      }
      setNotice(`已导入 ${files.length} 个文件`)
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败')
      await refresh()
    } finally {
      setBusy(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  async function retry(document: KnowledgeDocument) {
    setError('')
    try {
      await retryKnowledgeDocument(document.doc_id)
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '重试失败')
    }
  }

  async function remove(document: KnowledgeDocument) {
    setError('')
    try {
      await deleteKnowledgeDocument(document.doc_id)
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败')
    }
  }

  async function saveSettings() {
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
      const updated = await updateKnowledgeSettings(payload)
      setSettings(updated)
      setNotice('设置已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存设置失败')
    } finally {
      setBusy(false)
    }
  }

  async function testConnection() {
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

  async function clearToken() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (desktop) await desktopInvoke('clear_knowledge_token')
      const updated = await updateKnowledgeSettings({
        backend,
        remote_url: remoteUrl.trim(),
        token: '',
      })
      setSettings(updated)
      setToken('')
      setNotice('知识令牌已清除')
    } catch (err) {
      setError(err instanceof Error ? err.message : '清除令牌失败')
    } finally {
      setBusy(false)
    }
  }

  async function clearAll() {
    setBusy(true)
    setError('')
    try {
      await clearKnowledgeLibrary()
      setConfirmClear(false)
      setNotice('本地知识库已清空')
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '清空失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-6 px-6 py-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.2em] text-muted-foreground">Local library</p>
          <h1 className="text-2xl font-semibold">本地知识库</h1>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => navigate('/workspace')}>
            <ArrowLeft className="mr-2 h-4 w-4" /> 返回工作区
          </Button>
          <Button variant="outline" onClick={() => navigate('/')}>
            主页
          </Button>
        </div>
      </header>

      {error && <div className="rounded-md border border-destructive/40 bg-destructive/5 px-4 py-3 text-sm text-destructive">{error}</div>}
      {notice && <div className="rounded-md border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm">{notice}</div>}

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="pb-2"><CardTitle className="text-sm text-muted-foreground">文档</CardTitle></CardHeader>
          <CardContent><p className="text-3xl font-semibold">{library?.stats.documents ?? 0}</p></CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2"><CardTitle className="text-sm text-muted-foreground">可检索</CardTitle></CardHeader>
          <CardContent><p className="text-3xl font-semibold">{library?.stats.ready ?? 0}</p></CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2"><CardTitle className="text-sm text-muted-foreground">占用</CardTitle></CardHeader>
          <CardContent><p className="text-3xl font-semibold">{bytesText(library?.stats.bytes ?? 0)}</p></CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2"><Database className="h-4 w-4" /> 文档</CardTitle>
          <div className="flex gap-2">
            <select
              className="rounded-md border bg-background px-2 text-sm"
              value={projectFilter}
              onChange={(event) => setProjectFilter(event.target.value)}
              aria-label="按项目筛选"
            >
              <option value="">全部项目</option>
              {projects.map((project) => (
                <option key={project} value={project}>
                  项目 {project.slice(0, 8)}（导入到此项目）
                </option>
              ))}
            </select>
            <input
              ref={fileRef}
              type="file"
              multiple
              accept=".md,.markdown,.txt,.csv,.pdf,.docx"
              className="hidden"
              onChange={(event) => void importFiles(event.target.files)}
            />
            <Button onClick={() => fileRef.current?.click()} disabled={busy}>
              <Upload className="mr-2 h-4 w-4" /> 导入资料
            </Button>
            <Button variant="outline" onClick={() => setConfirmClear(true)} disabled={busy || !library?.stats.documents}>
              <Trash2 className="mr-2 h-4 w-4" /> 清空
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-2">
          {documents.length ? documents.map((document) => (
            <div key={document.doc_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{document.title}</p>
                <p className="text-xs text-muted-foreground">
                  {document.source_kind === 'run_summary' ? '运行记忆' : document.source_kind === 'saved_answer' ? '已保存回答' : '本地资料'}
                  {document.project_id ? ` · 项目 ${document.project_id.slice(0, 8)}` : ''} · {bytesText(document.size_bytes)}
                </p>
                {document.status === 'failed' && <p className="text-xs text-destructive">{document.error}</p>}
              </div>
              <div className="flex gap-2">
                {document.status === 'failed' && (
                  <Button variant="outline" size="sm" onClick={() => void retry(document)}>
                    <RefreshCw className="mr-1 h-3 w-3" /> 重试
                  </Button>
                )}
                <Button variant="ghost" size="sm" onClick={() => void remove(document)}>
                  <Trash2 className="h-3 w-3" />
                </Button>
              </div>
            </div>
          )) : <p className="py-8 text-center text-sm text-muted-foreground">还没有本地资料。导入 PDF、DOCX、Markdown、TXT 或 CSV。</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>知识后端</CardTitle></CardHeader>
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
                  className="w-full rounded-md border bg-background px-3 py-2"
                  value={remoteUrl}
                  onChange={(event) => setRemoteUrl(event.target.value)}
                  placeholder="https://example.com"
                />
              </label>
              <label className="space-y-1 text-sm">
                <span>知识令牌</span>
                <input
                  className="w-full rounded-md border bg-background px-3 py-2"
                  type="password"
                  value={token}
                  onChange={(event) => setToken(event.target.value)}
                  placeholder={settings?.has_token ? '已保存在系统凭据库' : 'kb_...'}
                />
              </label>
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => void saveSettings()} disabled={busy}>保存设置</Button>
            {backend === 'remote' && (
              <Button variant="outline" onClick={() => void testConnection()} disabled={busy}>测试连接</Button>
            )}
            {desktop && settings?.has_token && (
              <Button variant="outline" onClick={() => void clearToken()} disabled={busy}>
                清除令牌
              </Button>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            远程只查询服务器共享文献库，不发送本地文档、文件名、路径或令牌以外的内容。
          </p>
        </CardContent>
      </Card>

      <Dialog open={confirmClear} onOpenChange={setConfirmClear}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>清空本地知识库？</DialogTitle>
            <DialogDescription>文档、片段、索引和存储文件都会删除，无法撤销。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmClear(false)}>取消</Button>
            <Button variant="destructive" onClick={() => void clearAll()} disabled={busy}>确认清空</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </main>
  )
}
