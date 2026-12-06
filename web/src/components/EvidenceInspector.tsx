import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { X } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '@/components/ContextMenu'
import type { ChatKnowledgeEvidence, ChatKnowledgeSource } from '@/lib/types'
import { cn } from '@/lib/utils'

/** 一条证据属于哪条消息；检查器跨消息聚合，选中必须带回消息 id。 */
export interface InspectorEvidence extends ChatKnowledgeEvidence {
  messageId: number
}

export interface EvidenceSelection {
  messageId: number
  evidenceId: string
}

interface EvidenceGroup {
  key: string
  title: string
  year?: string
  url?: string
  snippets: InspectorEvidence[]
}

function groupEvidence(
  entries: InspectorEvidence[],
  sources: ChatKnowledgeSource[],
): EvidenceGroup[] {
  const sourceById = new Map(sources.map((source) => [source.source_id, source]))
  const groups = new Map<string, EvidenceGroup>()
  const seen = new Set<string>()
  for (const entry of entries) {
    const dedupeKey = `${entry.messageId}:${entry.evidence_id}`
    if (seen.has(dedupeKey)) continue
    seen.add(dedupeKey)
    const source = entry.source_id ? sourceById.get(entry.source_id) : undefined
    const key = entry.source_id || entry.reference_id || entry.evidence_id
    const group = groups.get(key) ?? {
      key,
      title: source?.title || entry.title || '证据',
      year: source?.year || entry.year,
      url: source?.url || entry.url,
      snippets: [],
    }
    group.snippets.push(entry)
    groups.set(key, group)
  }
  return [...groups.values()]
}

/**
 * 右侧只读证据检查器：按文献聚合片段，选中模型与正文 [E#] 共用。
 * 窄屏收进右侧抽屉；没有证据时整块不渲染。
 */
export function EvidenceInspector({
  entries,
  sources,
  selected,
  onSelect,
  pinned,
  onTogglePin,
  open,
  onClose,
  style,
}: {
  entries: InspectorEvidence[]
  sources: ChatKnowledgeSource[]
  selected: EvidenceSelection | null
  onSelect: (selection: EvidenceSelection) => void
  pinned: boolean
  onTogglePin: () => void
  open: boolean
  onClose: () => void
  style?: CSSProperties
}) {
  const panelRef = useRef<HTMLElement>(null)
  const [contextMenu, setContextMenu] = useState<
    { x: number; y: number; entry: InspectorEvidence; url?: string } | null
  >(null)
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, open])

  useEffect(() => {
    if (!open || !window.matchMedia?.('(max-width: 1279px)').matches) return
    const previous = document.activeElement as HTMLElement | null
    panelRef.current?.focus()
    return () => previous?.focus()
  }, [open])

  useEffect(() => {
    if (!selected) return
    document
      .getElementById(`inspector-${selected.messageId}-${selected.evidenceId}`)
      ?.scrollIntoView?.({ block: 'nearest' })
  }, [selected])

  if (entries.length === 0) return null
  const groups = groupEvidence(entries, sources)

  async function copyCitation(entry: InspectorEvidence, title?: string): Promise<void> {
    const text = `[${entry.evidence_id}] ${title ?? entry.title ?? ''}`.trim()
    try {
      await navigator.clipboard?.writeText(text)
    } catch {
      // 剪贴板不可用时保持菜单可用。
    }
  }

  const contextMenuItems: ContextMenuItem[] = contextMenu
    ? [
        {
          id: 'copy-citation',
          label: '复制引用',
          onSelect: () => void copyCitation(contextMenu.entry, contextMenu.entry.title),
        },
        {
          id: 'open-source',
          label: '打开来源',
          disabled: !contextMenu.url,
          onSelect: () => {
            if (contextMenu.url) window.open(contextMenu.url, '_blank', 'noopener')
          },
        },
      ]
    : []

  return (
    <>
      {open && (
        <div
          aria-hidden="true"
          className="fixed inset-0 z-40 bg-black/30 xl:hidden"
          onClick={onClose}
        />
      )}
      <aside
        ref={panelRef}
        id="pane-inspector"
        tabIndex={-1}
        style={style}
        aria-label="证据检查器"
        className={cn(
          'z-50 flex w-[min(380px,92vw)] shrink-0 flex-col border-l border-border bg-card outline-none xl:static xl:z-auto xl:w-[340px] xl:translate-x-0',
          open
            ? 'fixed inset-y-0 right-0 translate-x-0'
            : 'fixed inset-y-0 right-0 translate-x-full xl:static',
        )}
      >
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2">
          <div>
            <div className="text-xs font-medium">证据检查器</div>
            <div className="text-[11px] text-muted-foreground">
              <span>来源 {groups.length}</span>
              <span className="ml-2">片段 {entries.length}</span>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              aria-pressed={pinned}
              onClick={onTogglePin}
              className={cn(
                'rounded-md border border-border px-2 py-1 text-[11px] hover:bg-muted',
                pinned && 'bg-muted text-foreground',
              )}
            >
              {pinned ? '已固定' : '固定'}
            </button>
            <button
              type="button"
              aria-label="关闭证据检查器"
              onClick={onClose}
              className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground xl:hidden"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
          {groups.map((group) => (
            <section key={group.key} className="mb-4 last:mb-0">
              <h3 className="text-xs font-medium leading-5">
                <button
                  type="button"
                  onClick={() =>
                    onSelect({
                      messageId: group.snippets[0].messageId,
                      evidenceId: group.snippets[0].evidence_id,
                    })
                  }
                  className="text-left hover:underline"
                >
                  {group.title}
                </button>
                {group.year && (
                  <span className="ml-1 font-normal text-muted-foreground">{group.year}</span>
                )}
                {group.url && (
                  <a
                    href={group.url}
                    target="_blank"
                    rel="noreferrer"
                    className="ml-1 font-normal text-primary underline-offset-2 hover:underline"
                  >
                    原文
                  </a>
                )}
              </h3>
              <ul className="mt-1 space-y-1">
                {group.snippets.map((entry) => {
                  const active =
                    selected?.messageId === entry.messageId &&
                    selected.evidenceId === entry.evidence_id
                  return (
                    <li key={`${entry.messageId}-${entry.evidence_id}`}>
                      <button
                        type="button"
                        id={`inspector-${entry.messageId}-${entry.evidence_id}`}
                        onContextMenu={(event) => {
                          event.preventDefault()
                          setContextMenu({
                            x: event.clientX,
                            y: event.clientY,
                            entry,
                            url: group.url,
                          })
                        }}
                        onClick={() =>
                          onSelect({
                            messageId: entry.messageId,
                            evidenceId: entry.evidence_id,
                          })
                        }
                        className={cn(
                          'w-full rounded-md border px-2 py-1.5 text-left text-[11px] leading-5 hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary',
                          active
                            ? 'border-primary bg-muted'
                            : 'border-transparent text-muted-foreground',
                        )}
                      >
                        <span className="mr-1 font-mono text-primary">[{entry.evidence_id}]</span>
                        {entry.locator && (
                          <span className="mr-1 font-mono text-muted-foreground">
                            {entry.locator}
                          </span>
                        )}
                        {entry.content ? (
                          <span className="line-clamp-4 whitespace-pre-wrap break-words">
                            {entry.content}
                          </span>
                        ) : (
                          <span>{entry.title || '无正文'}</span>
                        )}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
      </aside>
      <ContextMenu
        open={contextMenu !== null}
        x={contextMenu?.x ?? 0}
        y={contextMenu?.y ?? 0}
        ariaLabel="证据菜单"
        items={contextMenuItems}
        onClose={() => setContextMenu(null)}
      />
    </>
  )
}
