import { useEffect, useRef, useState, type FormEvent } from 'react'
import { FolderOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { ApiError } from '@/lib/api'
import { desktopInvoke, isDesktop } from '@/lib/host'

/** 本地 10x 目录登记：不经过 LLM，QC 成功后由消息区接管后续人工 gate。 */
export function LocalInputDialog({
  onSubmit,
  defaultPath = '',
}: {
  onSubmit: (path: string) => Promise<void>
  /** 项目工作目录：对话框首次打开时预填，用户可改写 */
  defaultPath?: string
}) {
  const [open, setOpen] = useState(false)
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const lastDefault = useRef(defaultPath)
  const desktop = isDesktop()

  useEffect(() => {
    function onDrop(event: Event) {
      const [first] = (event as CustomEvent<string[]>).detail ?? []
      if (!first) return
      setPath(first)
      setError(null)
      setOpen(true)
    }
    window.addEventListener('cellspatio:drop', onDrop)
    return () => window.removeEventListener('cellspatio:drop', onDrop)
  }, [])

  async function browse(kind: 'folder' | 'file') {
    try {
      const selected = await desktopInvoke<string | null>('pick_input', { kind })
      if (selected) setPath(selected)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法打开文件选择器')
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!path.trim() || busy) return
    setBusy(true)
    setError(null)
    try {
      await onSubmit(path.trim())
      setOpen(false)
      setPath('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '本地输入登记失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (busy) return
        if (next) {
          setPath((current) =>
            !current || current === lastDefault.current ? defaultPath : current,
          )
          lastDefault.current = defaultPath
        }
        setOpen(next)
        setError(null)
      }}
    >
      <DialogTrigger render={<Button variant="outline" className="min-h-9" />}>
        <FolderOpen className="size-4" aria-hidden="true" />
        本地数据
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>本地 10x 数据</DialogTitle>
            <DialogDescription>
              直接读取本机目录，不经过模型。QC 在本机运行；过滤、PCA、聚类与 marker 仍各自需要人工授权。
            </DialogDescription>
          </DialogHeader>
          <label className="block space-y-1 text-xs">
            <span>数据目录或 counts CSV 的绝对路径</span>
            <Input
              name="local-input-path"
              autoComplete="off"
              aria-label="本地数据目录"
              value={path}
              disabled={busy}
              placeholder="D:/data/pbmc3k/filtered_gene_bc_matrices/hg19"
              onChange={(event) => setPath(event.target.value)}
            />
            {desktop && (
              <div className="flex gap-2 pt-1">
                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void browse('folder')}>
                  选择目录
                </Button>
                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void browse('file')}>
                  选择 CSV
                </Button>
              </div>
            )}
          </label>
          <p className="text-xs text-muted-foreground">
            10x 目录需包含 matrix.mtx、barcodes.tsv 与 features.tsv（支持 .gz）。首次运行需加载
            R/Seurat，可能耗时数十秒。
          </p>
          {error && (
            <p role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <DialogClose disabled={busy}>取消</DialogClose>
            <Button type="submit" disabled={busy || !path.trim()}>
              {busy ? '正在运行 QC…' : '开始 QC'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
