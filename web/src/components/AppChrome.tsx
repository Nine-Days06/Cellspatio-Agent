/** 桌面工作台外壳：标题栏、左侧图标栏与底部状态栏。
 *
 * 只负责表现与导航；业务状态由各页面传入，避免外壳复制页面状态。
 */
import { BookOpen, LayoutPanelLeft, Settings } from 'lucide-react'
import { ThemeToggle } from '@/components/ThemeToggle'
import { navigate } from '@/lib/navigation'
import { cn } from '@/lib/utils'

export type RailSection = 'workspace' | 'knowledge' | 'settings'

export function AppTitleBar({
  project,
  session,
  state,
  stateTone = 'idle',
}: {
  project?: string
  session?: string
  state?: string
  stateTone?: 'ok' | 'warn' | 'idle'
}) {
  return (
    <header className="flex h-11 shrink-0 items-center gap-3 border-b border-border bg-card px-3">
      <button
        type="button"
        aria-label="返回主页"
        onClick={() => navigate('/')}
        className="flex items-center gap-2 rounded-sm px-1.5 py-1 text-[13px] font-semibold hover:bg-muted"
      >
        <span aria-hidden="true" className="grid size-4 place-items-center rounded-[3px] bg-primary">
          <span className="size-1.5 rounded-[1px] border border-primary-foreground" />
        </span>
        CellSpatio
      </button>
      {(project || session) && (
        <div className="flex min-w-0 items-center gap-2 text-[12px] text-muted-foreground">
          {project && <span className="truncate">{project}</span>}
          {project && session && <span className="text-border">/</span>}
          {session && <h1 className="truncate text-[12px] font-medium text-foreground">{session}</h1>}
        </div>
      )}
      {state && (
        <span className="flex shrink-0 items-center gap-1.5 text-[11px] text-muted-foreground">
          <span
            aria-hidden="true"
            className={cn(
              'size-1.5 rounded-full',
              stateTone === 'ok' && 'bg-primary',
              stateTone === 'warn' && 'bg-[color:var(--review)]',
              stateTone === 'idle' && 'bg-muted-foreground/50',
            )}
          />
          {state}
        </span>
      )}
      <div className="ml-auto flex items-center gap-1">
        <ThemeToggle />
      </div>
    </header>
  )
}

const railItems: { id: RailSection; label: string; icon: typeof LayoutPanelLeft; path: '/' | '/workspace' | '/knowledge' }[] = [
  { id: 'workspace', label: '工作台', icon: LayoutPanelLeft, path: '/workspace' },
  { id: 'knowledge', label: '知识库', icon: BookOpen, path: '/knowledge' },
  { id: 'settings', label: '主页与设置', icon: Settings, path: '/' },
]

export function AppRail({ active }: { active: RailSection }) {
  return (
    <nav aria-label="主导航" className="hidden w-[52px] shrink-0 flex-col items-center gap-1 border-r border-border bg-card py-2 md:flex">
      {railItems.map(({ id, label, icon: Icon, path }) => (
        <button
          key={id}
          type="button"
          aria-label={label}
          aria-current={active === id ? 'page' : undefined}
          onClick={() => navigate(path)}
          className={cn(
            'grid size-9 place-items-center rounded-[5px] text-muted-foreground hover:bg-muted hover:text-foreground',
            active === id && 'bg-accent text-accent-foreground',
          )}
        >
          <Icon className="size-4" aria-hidden="true" />
        </button>
      ))}
    </nav>
  )
}

export function StatusBar({ items, right }: { items: { ok?: boolean; label: string }[]; right?: string }) {
  return (
    <footer className="flex h-7 shrink-0 items-center gap-4 border-t border-border bg-card px-3 text-[10.5px] text-muted-foreground">
      {items.map((item) => (
        <span key={item.label} className="flex items-center gap-1.5 whitespace-nowrap">
          {item.ok !== undefined && (
            <span aria-hidden="true" className={cn('size-1.5 rounded-full', item.ok ? 'bg-primary' : 'bg-[color:var(--review)]')} />
          )}
          {item.label}
        </span>
      ))}
      {right && <span className="ml-auto whitespace-nowrap">{right}</span>}
    </footer>
  )
}
