/** 桌面工作台外壳：标题栏、左侧图标栏与底部状态栏。
 *
 * 只负责表现与导航；业务状态由各页面传入，避免外壳复制页面状态。
 */
import { BookOpen, FolderTree, History, LayoutPanelLeft, Minus, Settings, Square, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { ThemeToggle } from '@/components/ThemeToggle'
import { navigate } from '@/lib/navigation'
import { clearError } from '@/lib/errorLog'
import { desktopInvoke, isDesktop } from '@/lib/host'
import { cn } from '@/lib/utils'

export type RailSection = 'workspace' | 'runs' | 'knowledge' | 'settings'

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
  const desktop = isDesktop()
  return (
    <header
      data-testid="app-titlebar"
      data-tauri-drag-region="deep"
      className="flex h-11 shrink-0 items-center gap-3 border-b border-border bg-card px-3 select-none"
    >
      <button
        type="button"
        aria-label={desktop ? '返回工作台' : '返回主页'}
        onClick={() => navigate(desktop ? '/workspace' : '/')}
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
        {desktop && <WindowControls />}
      </div>
    </header>
  )
}

/** 无边框窗口的最小化/最大化/关闭按钮；桌面端各页标题栏共用。 */
export function WindowControls() {
  return (
    <div className="ml-1 flex items-center">
      <button
        type="button"
        aria-label="最小化"
        onClick={() => void desktopInvoke('window_minimize').catch(() => undefined)}
        className="grid size-8 place-items-center rounded-sm text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        <Minus className="size-4" aria-hidden="true" />
      </button>
      <button
        type="button"
        aria-label="最大化"
        onClick={() => void desktopInvoke('window_toggle_maximize').catch(() => undefined)}
        className="grid size-8 place-items-center rounded-sm text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        <Square className="size-3.5" aria-hidden="true" />
      </button>
      <button
        type="button"
        aria-label="关闭"
        onClick={() => void desktopInvoke('window_close').catch(() => undefined)}
        className="grid size-8 place-items-center rounded-sm text-muted-foreground hover:bg-[color:var(--review)] hover:text-white"
      >
        <X className="size-4" aria-hidden="true" />
      </button>
    </div>
  )
}

const railItems: {
  id: RailSection
  label: string
  icon: typeof LayoutPanelLeft
  path: '/' | '/workspace' | '/runs' | '/knowledge' | '/settings'
}[] = [
  { id: 'workspace', label: '工作台', icon: LayoutPanelLeft, path: '/workspace' },
  { id: 'runs', label: '运行', icon: History, path: '/runs' },
  { id: 'knowledge', label: '知识库', icon: BookOpen, path: '/knowledge' },
  { id: 'settings', label: '设置', icon: Settings, path: '/settings' },
]

export function AppRail({ active }: { active?: RailSection }) {
  return (
    <nav
      aria-label="主导航"
      className="order-2 flex w-full shrink-0 flex-row items-center justify-center gap-1 border-t border-border bg-card py-1 md:order-none md:w-14 md:flex-col md:justify-start md:border-t-0 md:border-r md:py-2"
    >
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
      {active === 'workspace' && (
        <button
          type="button"
          aria-label="项目与会话"
          onClick={() => {
            // 窄屏没有内联项目栏，按钮只负责打开抽屉。
            if (window.matchMedia?.('(max-width: 767px)').matches) {
              window.dispatchEvent(new CustomEvent('cellspatio:focus-projects'))
            } else {
              window.dispatchEvent(new CustomEvent('cellspatio:toggle-panel', { detail: 'projects' }))
            }
          }}
          className="hidden size-9 place-items-center rounded-[5px] text-muted-foreground hover:bg-muted hover:text-foreground md:grid"
        >
          <FolderTree className="size-4" aria-hidden="true" />
        </button>
      )}
    </nav>
  )
}

export interface StatusItem {
  ok?: boolean
  label: string
  detail?: string
}

export function StatusBar({ items, right }: { items: StatusItem[]; right?: string }) {
  const [open, setOpen] = useState<StatusItem | null>(null)
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  return (
    <footer className="relative flex h-7 shrink-0 items-center gap-4 border-t border-border bg-card px-3 text-[10.5px] text-muted-foreground">
      {items.map((item, index) => {
        const visibility = index > 1 ? 'hidden sm:flex' : 'flex'
        const content = (
          <>
            {item.ok !== undefined && (
              <span
                aria-hidden="true"
                className={cn('size-1.5 rounded-full', item.ok ? 'bg-primary' : 'bg-[color:var(--review)]')}
              />
            )}
            {item.label}
          </>
        )
        return item.detail ? (
          <button
            key={item.label}
            type="button"
            aria-expanded={open?.label === item.label}
            onClick={() => setOpen(open?.label === item.label ? null : item)}
            className={cn(visibility, 'items-center gap-1.5 whitespace-nowrap rounded px-1 hover:bg-muted')}
          >
            {content}
          </button>
        ) : (
          <span key={item.label} className={cn(visibility, 'items-center gap-1.5 whitespace-nowrap')}>
            {content}
          </span>
        )
      })}
      {right && <span className="ml-auto whitespace-nowrap">{right}</span>}
      {open && (
        <div className="absolute bottom-9 left-3 z-40 w-80 rounded-md border border-border bg-popover p-3 text-xs text-popover-foreground shadow-lg">
          <div role="dialog" aria-label={`${open.label} 详情`}>
            <div className="flex items-center justify-between">
              <p className="font-medium">{open.label}</p>
              <button
                type="button"
                className="rounded px-1 text-muted-foreground hover:bg-muted"
                onClick={() => setOpen(null)}
                aria-label="关闭状态详情"
              >
                Esc
              </button>
            </div>
            <p className="mt-2 whitespace-pre-wrap leading-5 text-muted-foreground">{open.detail}</p>
            {open.label.startsWith('最近错误') && (
              <button
                type="button"
                className="mt-2 rounded border border-border px-2 py-0.5 hover:bg-muted"
                onClick={() => {
                  clearError()
                  setOpen(null)
                }}
              >
                清除错误
              </button>
            )}
          </div>
        </div>
      )}
    </footer>
  )
}

/** 版本号唯一来源；页脚与工作台状态栏共用。 */
export const APP_VERSION = 'v0.1.0'

/** 非工作台页面的轻量页脚，保证每个路由都有 contentinfo。 */
export function AppFooter() {
  return (
    <footer className="flex h-7 shrink-0 items-center justify-between border-t border-border bg-card px-3 text-[10.5px] text-muted-foreground">
      <span>
        <span className="font-medium text-foreground">CellSpatio</span>
        <span className="ml-2">本地优先</span>
      </span>
      <span>{APP_VERSION}</span>
    </footer>
  )
}

/** 常驻应用外壳：标题栏 + 左侧导航 + 内容区 + 可选页脚。
 *
 * 由路由容器在页面 key 之外渲染，切页时外壳保持挂载，只替换内容区。
 */
export function AppShell({
  active,
  showFooter = true,
  children,
}: {
  active?: RailSection
  showFooter?: boolean
  children: ReactNode
}) {
  return (
    <div
      data-testid="app-shell"
      className="flex h-dvh flex-col overflow-hidden bg-background text-foreground"
    >
      <AppTitleBar />
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <AppRail active={active} />
        <div className="order-1 flex min-h-0 min-w-0 flex-1 flex-col md:order-none">{children}</div>
      </div>
      {showFooter && <AppFooter />}
    </div>
  )
}
