import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Database, RefreshCw, Trash2, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { AppFooter, WindowControls } from '@/components/AppChrome'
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
  importKnowledgeDocument,
  listProjects,
  retryKnowledgeDocument,
} from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { isDesktop } from '@/lib/host'
import { KnowledgeConnectionCard } from '@/components/KnowledgeConnectionCard'
import { useFileDrop } from '@/lib/useFileDrop'
import { DropOverlay } from '@/components/DropOverlay'
import type {
  KnowledgeDocument,
  KnowledgeLibraryView,
  Project,
} from '@/lib/types'

const bytesText = (value: number) => {
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

export function KnowledgePage() {
  const [library, setLibrary] = useState<KnowledgeLibraryView | null>(null)
  const [projectOptions, setProjectOptions] = useState<Project[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [projectFilter, setProjectFilter] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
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

  async function importFiles(files: FileList | File[] | null) {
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

  const fileDrop = useFileDrop({
    accept: (file) => /\.(md|markdown|txt|csv|pdf|docx)$/i.test(file.name),
    onFiles: (files) => importFiles(files),
    rejectMessage: (file) => `不支持的文件类型：${file.name}`,
  })
  const desktop = isDesktop()

  return (
    <div
      className="relative flex min-h-dvh flex-col bg-background text-foreground"
      {...fileDrop.handlers}
    >
    <header
      data-tauri-drag-region="deep"
      className="flex items-center justify-between border-b border-border px-6 py-3"
    >
      <span className="text-sm font-semibold">本地知识库</span>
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
          aria-label="导航：主页"
          onClick={() => navigate('/')}
          className="rounded px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          主页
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
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-6 py-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-[11px] text-muted-foreground">本地资料库</p>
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
              name="knowledge-project-filter"
              className="rounded-md border bg-background px-2 text-sm text-foreground"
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
              name="knowledge-files"
              autoComplete="off"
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
                  <span className="font-medium text-foreground/80">
                    {document.source_kind === 'run_summary' ? '运行记忆' : document.source_kind === 'saved_answer' ? '已保存回答' : '本地资料'}
                  </span>
                  <span className="ml-2">大小 {bytesText(document.size_bytes)}</span>
                  {document.project_id && <span className="ml-2">项目 {document.project_id.slice(0, 8)}</span>}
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

      <KnowledgeConnectionCard />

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
    <AppFooter />
    </div>
  )
}
