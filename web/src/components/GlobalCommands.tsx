/** 全局命令接线：把键盘快捷键与原生菜单事件都交给命令注册表。
 *
 * 只挂监听、不渲染；命令的唯一来源是 `@/lib/commands`。
 */
import { useEffect } from 'react'
import { isDesktop } from '@/lib/host'
import { matchShortcut, menuActionToCommand, runCommandId } from '@/lib/commands'

export function GlobalCommands() {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const command = matchShortcut(event)
      if (!command) return
      event.preventDefault()
      void runCommandId(command.id)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    if (!isDesktop()) return
    let dispose: (() => void) | undefined
    void window.__TAURI__?.event
      ?.listen<string>('cellspatio://menu', (event) => {
        const commandId = menuActionToCommand(event.payload)
        if (commandId) void runCommandId(commandId)
      })
      .then((unlisten) => {
        dispose = unlisten
      })
    return () => dispose?.()
  }, [])

  return null
}
