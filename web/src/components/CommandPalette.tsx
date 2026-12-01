/** 全局命令面板：只做导航与本地匹配，不新增搜索服务。 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, FolderPlus, Plus, Search } from 'lucide-react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { createProject, createSession, listProjects, listSessions } from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { cn } from '@/lib/utils'

interface Command {
  id: string
  group: '前往' | '设置' | '新建' | '会话' | '项目'
  label: string
  hint?: string
  run: () => void | Promise<void>
}

export function CommandPalette() {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [sessions, setSessions] = useState<{ id: string; title: string }[]>([])
  const [projects, setProjects] = useState<{ id: string; label: string }[]>([])
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setOpen((value) => !value)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    if (!open) return
    setQuery('')
    setActive(0)
    void Promise.all([listSessions(true), listProjects(true)])
      .then(([sessionData, projectData]) => {
        setSessions(
          sessionData.sessions
            .filter((session) => !session.archived_at)
            .slice(0, 20)
            .map((session) => ({ id: session.id, title: session.title })),
        )
        setProjects(
          projectData.projects
            .filter((project) => !project.archived_at)
            .slice(0, 20)
            .map((project) => ({ id: project.id, label: project.label })),
        )
      })
      .catch(() => undefined)
  }, [open])

  const commands = useMemo<Command[]>(() => {
    const go = (path: string) => () => {
      setOpen(false)
      navigate(path as '/' | '/workspace' | '/knowledge' | '/settings')
    }
    const openSession = (id: string) => {
      setOpen(false)
      navigate('/workspace', `session=${encodeURIComponent(id)}`)
      window.dispatchEvent(new CustomEvent('cellspatio:open-session', { detail: id }))
    }
    const openProject = (id: string) => {
      setOpen(false)
      navigate('/workspace', `project=${encodeURIComponent(id)}`)
      window.dispatchEvent(new CustomEvent('cellspatio:open-project', { detail: id }))
    }
    const base: Command[] = [
      { id: 'go-workspace', group: '前往', label: '工作台', run: go('/workspace') },
      { id: 'go-knowledge', group: '前往', label: '本地知识库', run: go('/knowledge') },
      { id: 'go-home', group: '前往', label: '主页', run: go('/') },
      { id: 'go-settings', group: '设置', label: '设置', run: go('/settings') },
      {
        id: 'new-session',
        group: '新建',
        label: '新建会话',
        run: async () => {
          const { session } = await createSession()
          window.dispatchEvent(new Event('cellspatio:refresh-navigation'))
          if (window.location.pathname === '/workspace') openSession(session.id)
          else {
            setOpen(false)
            navigate('/workspace', `session=${encodeURIComponent(session.id)}`)
          }
        },
      },
      {
        id: 'new-project',
        group: '新建',
        label: '新建项目',
        run: async () => {
          const { project } = await createProject(null)
          window.dispatchEvent(new Event('cellspatio:refresh-navigation'))
          openProject(project.id)
        },
      },
    ]
    return [
      ...base,
      ...sessions.map<Command>((session) => ({
        id: `session-${session.id}`,
        group: '会话',
        label: session.title,
        run: () => openSession(session.id),
      })),
      ...projects.map<Command>((project) => ({
        id: `project-${project.id}`,
        group: '项目',
        label: project.label,
        run: () => openProject(project.id),
      })),
    ]
  }, [projects, sessions])

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) return commands
    return commands.filter((command) => command.label.toLowerCase().includes(needle))
  }, [commands, query])

  useEffect(() => {
    setActive(0)
  }, [query])

  useEffect(() => {
    if (!open) return
    const selected = document.getElementById(`command-${visible[active]?.id ?? 'none'}`)
    selected?.scrollIntoView?.({ block: 'nearest' })
  }, [active, open, visible])

  function runCommand(command: Command | undefined) {
    if (!command) return
    void Promise.resolve(command.run()).catch(() => undefined)
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-lg gap-0 overflow-hidden p-0" showCloseButton={false}>
        <DialogTitle className="sr-only">命令面板</DialogTitle>
        <div className="flex items-center gap-2 border-b border-border px-3">
          <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'ArrowDown') {
                event.preventDefault()
                setActive((index) => Math.min(index + 1, visible.length - 1))
              } else if (event.key === 'ArrowUp') {
                event.preventDefault()
                setActive((index) => Math.max(index - 1, 0))
              } else if (event.key === 'Enter') {
                event.preventDefault()
                runCommand(visible[active])
              }
            }}
            role="combobox"
            aria-expanded="true"
            aria-controls="command-list"
            aria-activedescendant={visible[active] ? `command-${visible[active].id}` : undefined}
            aria-label="搜索命令、会话或项目"
            placeholder="搜索命令、会话或项目…"
            className="h-11 min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
          <kbd className="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">Esc</kbd>
        </div>
        <div ref={listRef} id="command-list" role="listbox" className="max-h-80 overflow-y-auto p-1">
          {visible.length === 0 && (
            <p className="px-3 py-6 text-center text-xs text-muted-foreground">没有匹配项</p>
          )}
          {visible.map((command, index) => {
            const firstOfGroup = index === 0 || visible[index - 1].group !== command.group
            return (
              <div key={command.id}>
                {firstOfGroup && (
                  <p className="px-2 pb-1 pt-2 text-[10.5px] text-muted-foreground">{command.group}</p>
                )}
                <button
                  id={`command-${command.id}`}
                  type="button"
                  role="option"
                  aria-selected={index === active}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => runCommand(command)}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-[4px] px-2 py-2 text-left text-[13px]',
                    index === active ? 'bg-accent text-accent-foreground' : 'text-foreground',
                  )}
                >
                  {command.group === '新建' ? (
                    command.id === 'new-project' ? <FolderPlus className="size-3.5" /> : <Plus className="size-3.5" />
                  ) : (
                    <ArrowRight className="size-3.5 text-muted-foreground" aria-hidden="true" />
                  )}
                  <span className="truncate">{command.label}</span>
                </button>
              </div>
            )
          })}
        </div>
      </DialogContent>
    </Dialog>
  )
}
