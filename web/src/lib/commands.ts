/** 单一命令注册表：命令面板、全局快捷键与原生菜单都从这份定义取动作。
 *
 * `id` 与 Rust 菜单动作 id 对齐；菜单点击后 emit `cellspatio://menu`，
 * 前端经 `menuActionToCommand` 映射到这里的命令，未知动作被安全忽略。
 */
import { createProject, createSession } from '@/lib/api'
import { navigate } from '@/lib/navigation'
import { desktopInvoke } from '@/lib/host'

export interface AppCommand {
  /** 与菜单动作 id 共用；命令面板也用它做唯一键。 */
  id: string
  label: string
  group: string
  /** 展示用快捷键文案，例如 Ctrl+N。 */
  shortcut?: string
  /** 全局快捷键匹配；返回 true 表示命中该命令。 */
  matches?: (event: KeyboardEvent) => boolean
  enabled?: () => boolean
  run: () => void | Promise<void>
}

function primary(event: KeyboardEvent): boolean {
  return event.metaKey || event.ctrlKey
}

function emit(name: string, detail?: unknown): void {
  window.dispatchEvent(new CustomEvent(name, { detail }))
}

async function newSession(): Promise<void> {
  const { session } = await createSession()
  window.dispatchEvent(new Event('cellspatio:refresh-navigation'))
  navigate('/workspace', `session=${encodeURIComponent(session.id)}`)
  window.dispatchEvent(new CustomEvent('cellspatio:open-session', { detail: session.id }))
}

async function newProject(): Promise<void> {
  const { project } = await createProject(null)
  window.dispatchEvent(new Event('cellspatio:refresh-navigation'))
  navigate('/workspace', `project=${encodeURIComponent(project.id)}`)
  window.dispatchEvent(new CustomEvent('cellspatio:open-project', { detail: project.id }))
}

/** 命令定义；新增动作只改这里一处，菜单/面板/快捷键自动同步。 */
export const APP_COMMANDS: AppCommand[] = [
  {
    id: 'app.new-session',
    label: '新建会话',
    group: '文件',
    shortcut: 'Ctrl+N',
    matches: (event) => primary(event) && !event.shiftKey && event.key.toLowerCase() === 'n',
    run: newSession,
  },
  {
    id: 'app.new-project',
    label: '新建项目',
    group: '文件',
    shortcut: 'Ctrl+Shift+N',
    matches: (event) => primary(event) && event.shiftKey && event.key.toLowerCase() === 'n',
    run: newProject,
  },
  {
    id: 'app.import',
    label: '导入数据…',
    group: '文件',
    shortcut: 'Ctrl+O',
    matches: (event) => primary(event) && !event.shiftKey && event.key.toLowerCase() === 'o',
    run: () => emit('cellspatio:import'),
  },
  {
    id: 'app.settings',
    label: '设置…',
    group: '文件',
    shortcut: 'Ctrl+,',
    matches: (event) => primary(event) && !event.shiftKey && event.key === ',',
    run: () => navigate('/settings'),
  },
  {
    id: 'app.rename',
    label: '重命名',
    group: '编辑',
    shortcut: 'F2',
    matches: (event) => event.key === 'F2' && !event.metaKey && !event.ctrlKey && !event.altKey,
    run: () => emit('cellspatio:rename-active'),
  },
  {
    id: 'app.quit',
    label: '退出',
    group: '文件',
    shortcut: 'Ctrl+Q',
    matches: (event) =>
      primary(event) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'q',
    run: async () => {
      await desktopInvoke('window_close').catch(() => undefined)
    },
  },
  {
    id: 'view.toggle-projects',
    label: '显示项目栏',
    group: '视图',
    shortcut: 'Ctrl+Alt+1',
    matches: (event) => primary(event) && event.altKey && event.key === '1',
    run: () => emit('cellspatio:toggle-panel', 'projects'),
  },
  {
    id: 'view.toggle-spine',
    label: '显示阶段脊柱',
    group: '视图',
    shortcut: 'Ctrl+Alt+2',
    matches: (event) => primary(event) && event.altKey && event.key === '2',
    run: () => emit('cellspatio:toggle-panel', 'spine'),
  },
  {
    id: 'view.toggle-inspector',
    label: '显示证据检查器',
    group: '视图',
    shortcut: 'Ctrl+Alt+3',
    matches: (event) => primary(event) && event.altKey && event.key === '3',
    run: () => emit('cellspatio:toggle-panel', 'inspector'),
  },
  {
    id: 'view.toggle-theme',
    label: '切换主题',
    group: '视图',
    shortcut: 'Ctrl+Shift+L',
    matches: (event) => primary(event) && event.shiftKey && event.key.toLowerCase() === 'l',
    run: () => emit('cellspatio:toggle-theme'),
  },
]

/** 菜单动作 id → 命令 id；只登记会转发给前端的动作。 */
const MENU_ACTION_COMMAND: Record<string, string> = {
  'app.new-session': 'app.new-session',
  'app.new-project': 'app.new-project',
  'app.import': 'app.import',
  'app.settings': 'app.settings',
  'view.toggle-projects': 'view.toggle-projects',
  'view.toggle-spine': 'view.toggle-spine',
  'view.toggle-inspector': 'view.toggle-inspector',
  'view.toggle-theme': 'view.toggle-theme',
}

export function getCommand(id: string): AppCommand | undefined {
  return APP_COMMANDS.find((command) => command.id === id)
}

export function menuActionToCommand(actionId: string): string | undefined {
  return MENU_ACTION_COMMAND[actionId]
}

/** 找到匹配当前按键的命令；无匹配返回 undefined。 */
export function matchShortcut(event: KeyboardEvent): AppCommand | undefined {
  return APP_COMMANDS.find((command) => command.matches?.(event))
}

export function runCommandId(id: string): Promise<void> {
  const command = getCommand(id)
  if (!command) return Promise.resolve()
  if (command.enabled && !command.enabled()) return Promise.resolve()
  return Promise.resolve(command.run()).catch(() => undefined)
}
