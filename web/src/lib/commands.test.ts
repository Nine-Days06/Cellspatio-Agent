import { describe, expect, it } from 'vitest'
import {
  APP_COMMANDS,
  getCommand,
  matchShortcut,
  menuActionToCommand,
} from '@/lib/commands'

function key(init: KeyboardEventInit): KeyboardEvent {
  return new KeyboardEvent('keydown', init)
}

describe('command registry', () => {
  it('命令 id 唯一', () => {
    const ids = APP_COMMANDS.map((command) => command.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('要求实现的快捷键都能命中对应命令', () => {
    expect(matchShortcut(key({ key: 'n', ctrlKey: true }))?.id).toBe('app.new-session')
    expect(matchShortcut(key({ key: 'n', ctrlKey: true, shiftKey: true }))?.id).toBe('app.new-project')
    expect(matchShortcut(key({ key: ',', ctrlKey: true }))?.id).toBe('app.settings')
    expect(matchShortcut(key({ key: 'F2' }))?.id).toBe('app.rename')
  })

  it('不与既有 Ctrl+K、Ctrl+1/2/3 冲突', () => {
    expect(matchShortcut(key({ key: 'k', ctrlKey: true }))).toBeUndefined()
    expect(matchShortcut(key({ key: '1', ctrlKey: true }))).toBeUndefined()
    expect(matchShortcut(key({ key: '2', ctrlKey: true }))).toBeUndefined()
    expect(matchShortcut(key({ key: '3', ctrlKey: true }))).toBeUndefined()
  })

  it('菜单动作映射到已注册命令', () => {
    const forwarded = [
      'app.new-session',
      'app.new-project',
      'app.import',
      'app.settings',
      'view.toggle-projects',
      'view.toggle-spine',
      'view.toggle-inspector',
      'view.toggle-theme',
    ]
    for (const actionId of forwarded) {
      const commandId = menuActionToCommand(actionId)
      expect(commandId).toBe(actionId)
      expect(getCommand(commandId!)).toBeDefined()
    }
  })

  it('未知菜单动作安全忽略', () => {
    expect(menuActionToCommand('window.close')).toBeUndefined()
  })
})
