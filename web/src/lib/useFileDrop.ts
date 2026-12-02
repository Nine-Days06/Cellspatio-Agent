/** 通用文件拖放：接受类型过滤、全区域覆盖状态、拒绝提示。 */
import { useRef, useState, type DragEvent } from 'react'

export interface UseFileDropOptions {
  accept: (file: File) => boolean
  onFiles: (files: File[]) => void | Promise<void>
  rejectMessage?: (file: File) => string
}

export function useFileDrop({ accept, onFiles, rejectMessage }: UseFileDropOptions) {
  const [dragActive, setDragActive] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const depth = useRef(0)

  const handlers = {
    onDragEnter: (event: DragEvent) => {
      event.preventDefault()
      depth.current += 1
      setDragActive(true)
    },
    onDragOver: (event: DragEvent) => {
      event.preventDefault()
    },
    onDragLeave: (event: DragEvent) => {
      event.preventDefault()
      depth.current = Math.max(0, depth.current - 1)
      if (depth.current === 0) setDragActive(false)
    },
    onDrop: (event: DragEvent) => {
      event.preventDefault()
      depth.current = 0
      setDragActive(false)
      const files = Array.from(event.dataTransfer?.files ?? [])
      if (files.length === 0) return
      const accepted: File[] = []
      const rejected: File[] = []
      for (const file of files) (accept(file) ? accepted : rejected).push(file)
      if (rejected.length > 0) {
        setMessage(
          rejectMessage
            ? rejectMessage(rejected[0])
            : `不支持的文件类型：${rejected[0].name}`,
        )
      } else {
        setMessage(null)
      }
      if (accepted.length > 0) void onFiles(accepted)
    },
  }

  return { dragActive, message, clearMessage: () => setMessage(null), handlers }
}
